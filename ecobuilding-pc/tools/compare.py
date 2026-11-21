#!/usr/bin/env python3
import argparse
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import paho.mqtt.client as mqtt

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
FOG_DIR = PKG / "fog"
CLOUD_DIR = PKG / "cloud"
DEFAULT_CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"
OUT_CSV = CLOUD_DIR / "models" / "comparative.csv"
OUT_MD = CLOUD_DIR / "models" / "comparative.md"
MSG_PER_MIN = 24
HTTP_OVERHEAD_B = 450

ENERGY = {"I_ACTIVE_MA": 45.0, "T_ACTIVE_MS": 30.0, "T_CYCLE_S": 2.5,
          "I_RADIO_MA": 130.0, "T_FRAME_MS": 10.0,
          "I_MODEM_MA": 20.0, "I_LIGHT_MA": 0.8}

def estimate_energy():
    power = ENERGY
    active = power["I_ACTIVE_MA"] * power["T_ACTIVE_MS"] / 1000.0
    frame = power["I_RADIO_MA"] * power["T_FRAME_MS"] / 1000.0
    cycle_seconds = power["T_CYCLE_S"]
    status_every = 300.0
    frames_sync = 2 * cycle_seconds / status_every
    edge_charge = active + frames_sync * frame + power["I_LIGHT_MA"] * cycle_seconds
    radio_charge = active + 2 * frame + power["I_MODEM_MA"] * cycle_seconds
    edge_current, radio_current = edge_charge / cycle_seconds, radio_charge / cycle_seconds
    return {"S3": {"mA": edge_current, "mAh_day": edge_current * 24,
                   "why": "off between samples (light sleep), 1 status sync / 5 min"},
            "S2": {"mA": radio_current, "mAh_day": radio_current * 24,
                   "why": "kept associated, 1 publish + 1 verdict per sample"},
            "S1": {"mA": radio_current, "mAh_day": radio_current * 24,
                   "why": "same as S2 for the node (cloud leg is on the fog)"}}

def read_password(key):
    if os.environ.get(key):
        return os.environ[key]
    f = DEFAULT_CRED_FILE
    if f.is_file():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return ""

def get_json(url, timeout=8):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())

def wait_for_server(url, deadline_s=25):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            if get_json(url).get("ok"):
                return True
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(0.4)
    return False

class Prober:

    def __init__(self, host, port, n, interval):
        self.host, self.port, self.n, self.interval = host, port, n, interval
        self.pending = {}
        self.results = []
        self.lock = threading.Lock()
        self.client = None
        self.payload_up = None
        self.payload_down = None

    def _on_message(self, c, u, msg):
        try:
            d = json.loads(msg.payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        with self.lock:
            t0 = self.pending.pop(d.get("seq"), None)
            if t0 is not None:
                self.results.append(((time.time() - t0) * 1000.0,
                                     d.get("lat_ms"), d.get("ver"), d.get("occ")))
                self.payload_down = len(msg.payload)

    def run(self):
        pw = read_password("EDGE_PW")
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="equipe12-bench")
        c.username_pw_set("edge12", pw)
        c.on_message = self._on_message
        c.connect(self.host, self.port, keepalive=30)
        c.loop_start()
        c.subscribe("m2i2a/equipe12/fog/resultats", qos=1)
        time.sleep(0.5)
        seq0 = 950000
        sent = 0
        try:
            for i in range(self.n):
                seq = seq0 + i
                payload = json.dumps({"t": 21.0, "h": 50.0, "l": 1500, "m": 0,
                                      "mr": 0, "e": 0, "probe": 1,
                                      "seq": seq, "up": 0},
                                     separators=(",", ":"))
                self.payload_up = len(payload)
                with self.lock:
                    self.pending[seq] = time.time()
                c.publish("m2i2a/equipe12/edge/capteurs", payload, qos=1)
                sent += 1
                time.sleep(self.interval)
            time.sleep(2.0)
        finally:
            c.loop_stop()
            c.disconnect()
        with self.lock:
            got = list(self.results)
        return sent, got

def latency_stats(values):
    if not values:
        return {"n": 0}
    ms = sorted(values)
    return {"n": len(ms), "mean": round(statistics.fmean(ms), 1),
            "std": round(statistics.pstdev(ms), 1), "min": round(ms[0], 1),
            "p95": round(ms[max(0, int(len(ms) * 0.95) - 1)], 1),
            "max": round(ms[-1], 1)}

def time_edge_rules():
    import random
    rng = random.Random(7)
    em = json.loads((CLOUD_DIR / "edge_model.json").read_text())
    t0 = time.perf_counter()
    n = 2000
    for _ in range(n):
        l, m, mr = rng.randrange(0, 4096), rng.randint(0, 1), rng.randint(0, 1)
        score = em["bias"]
        if l > em["l_hi"]:
            score -= em["l_w"]
        if m:
            score -= em["m_w"]
        if mr:
            score -= em["mr_w"]
        occ = 1 if score <= 0 else 0
    dt = (time.perf_counter() - t0) / n * 1e6
    return dt, occ is not None

def main():
    pass

if __name__ == "__main__":
    main()
