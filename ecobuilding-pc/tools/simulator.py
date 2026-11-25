#!/usr/bin/env python3
import argparse
import json
import math
import os
import random
import socket
import sys
import threading
import time
from collections import deque
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
TOPIC_SENSORS = ROOT + "edge/capteurs"
TOPIC_STATUS = ROOT + "edge/status"
TOPIC_VERDICTS = ROOT + "fog/resultats"
TOPIC_MODEL = ROOT + "edge/commande/modele"
DEFAULT_CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"

EM_DEFAULT = {"l_hi": 1200, "mr_w": 2, "m_w": 1, "l_w": 2, "bias": 2}

def read_password(key, creds_file=None):
    if os.environ.get(key):
        return os.environ[key]
    path = Path(creds_file or os.environ.get("ECOBUILDING_AI_CRED_FILE")
                or DEFAULT_CRED_FILE)
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

def sensor_values(scenario, hour, rng):
    if scenario == "empty":
        occupied, light = False, False
    elif scenario == "busy":
        occupied, light = True, True
    elif scenario == "workday":
        occupied = 8 <= hour < 12 or 13 <= hour < 17
        light = occupied or 18 <= hour <= 22
    elif scenario == "evening":
        occupied = 19 <= hour <= 23
        light = occupied
    else:
        occupied = rng.random() < 0.4
        light = occupied or rng.random() < 0.2
    base_temperature = 20 + 3 * max(0, (hour - 6) * (20 - hour)) / 56.0
    temperature = base_temperature + (1.2 if occupied else 0) + rng.gauss(0, 0.15)
    humidity = 55 - (temperature - 20) * 1.8 + (2.5 if occupied else 0) + rng.gauss(0, 1.0)
    daylight = max(0.0, 1 - abs(hour - 13) / 6.5)
    light_level = 220 * daylight + (2300 if light else 0) + rng.gauss(0, 40)
    return round(temperature, 1), round(max(15, min(95, humidity)), 1), int(max(0, min(4095, light_level))), occupied

def plausible(t, h, l):
    return (not math.isnan(t) and not math.isnan(h)
            and -10 < t < 60 and 0 <= h <= 100 and 0 <= l <= 4095)

def edge_infer(l, m, mr, em):
    score = em["bias"]
    if l > em["l_hi"]:
        score -= em["l_w"]
    if m:
        score -= em["m_w"]
    if mr:
        score -= em["mr_w"]
    return 1 if score <= 0 else 0

class EdgeNode:

    def __init__(self, args):
        self.args = args
        self.rng = random.Random(args.seed)
        self.seq = 0
        self.t0 = time.time()
        self.hold = 0
        self.last_motion = -1e9
        self.em = dict(EM_DEFAULT, ver="default")
        self.buf = deque()
        self.n_dropped = 0
        self.n_sent = 0
        self.n_implausible = 0
        self.n_fault_now = 0
        self.next_fault = time.time() + args.fault_every
        self.client = None
        self.lock = threading.Lock()
        self.fatal = threading.Event()

    def sample(self):
        hour = time.localtime().tm_hour
        t, h, l, occ = sensor_values(self.args.scenario, hour, self.rng)
        if self.hold > 0:
            m, self.hold = 1, self.hold - 1
        else:
            m = 1 if (occ and self.rng.random() < 0.8) else 0
            if m:
                self.hold = 3
        if m:
            self.last_motion = time.time()
        mr = 1 if (m or time.time() - self.last_motion < 90) else 0
        if self.args.fault == "sensor":
            if time.time() >= self.next_fault:
                self.n_fault_now, self.next_fault = 3, time.time() + self.args.fault_every
            if self.n_fault_now > 0:
                self.n_fault_now -= 1
                t, h, l = self.rng.choice([(float("nan"), h, l), (t, h, 5000), (85.0, h, l),
                                           (t, h, -20)])
        return {"t": t, "h": h, "l": l, "m": m, "mr": mr}, occ

    def step(self):
        raw, _ = self.sample()
        t, h, l, m, mr = raw["t"], raw["h"], raw["l"], raw["m"], raw["mr"]
        if not plausible(t, h, l):
            self.n_implausible += 1
            print(f"[edge] implausible reading dropped (t={t}, h={h}, l={l})")
            return
        e = edge_infer(l, m, mr, self.em)
        payload = {"t": t, "h": h, "l": l, "m": m, "mr": mr, "e": e,
                   "seq": self.seq, "up": int((time.time() - self.t0) * 1000)}
        self.seq += 1
        if self.args.fault == "loss" and self.rng.random() < 0.3:
            print(f"[edge] sample seq={payload['seq']} lost on the wire (fault injection)")
            return
        with self.lock:
            self.buf.append(payload)
            while len(self.buf) > self.args.buffer:
                self.buf.popleft()
                self.n_dropped += 1
        online = self.flush()
        print(f"[edge-sim] {'' if online else '(buffered) '}{dumps(payload)}")

    def flush(self):
        with self.lock:
            if self.client is None or not self.client.is_connected():
                return False
            while self.buf:
                p = self.buf.popleft()
                self.client.publish(TOPIC_SENSORS, dumps(p), qos=1)
                self.n_sent += 1
            return True

    def publish_status(self):
        st = {"node": "edge-sim", "wifi": "ok", "rssi": -38 - self.rng.randint(0, 12),
              "ip": self.args.ip or "", "buf": len(self.buf), "dropped": self.n_dropped,
              "seq": self.seq, "up": int((time.time() - self.t0) * 1000),
              "sent": self.n_sent, "implausible": self.n_implausible,
              "model": self.em.get("ver", "default"), "fault": self.args.fault}
        if self.client is not None and self.client.is_connected():
            self.client.publish(TOPIC_STATUS, dumps(st), qos=1, retain=True)

def dumps(obj):
    return json.dumps(obj, separators=(",", ":"))

def local_ip(broker, port):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((broker, port))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""

def main():
    pass

if __name__ == "__main__":
    main()
