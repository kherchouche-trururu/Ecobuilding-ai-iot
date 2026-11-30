#!/usr/bin/env python3
import argparse
import json
import random
import time

import paho.mqtt.client as mqtt
from pathlib import Path
import os

ROOT = "m2i2a/equipe12/"
CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"

def read_password(key):
    if os.environ.get(key):
        return os.environ[key]
    if CRED_FILE.is_file():
        for line in CRED_FILE.read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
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

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--interval", type=float, default=2.5)
    ap.add_argument("--scenario", default="workday",
                    choices=["empty", "busy", "workday", "evening", "random"])
    args = ap.parse_args()

    pw = read_password("EDGE_PW")
    rng = random.Random(42)
    seq = 0
    t0 = time.time()
    hold = 0
    last_motion = -1e9

    def edge_infer(l, m, mr):
        score = 2
        if l > 1200: score -= 1
        if m:        score -= 1
        if mr:       score -= 2
        return 1 if score <= 0 else 0

    def on_connect(c, u, f, rc, props=None):
        if rc == 0:
            print(f"[edge-sim] connected to {args.broker}")
            c.subscribe(ROOT + "fog/resultats", qos=1)
        else:
            raise SystemExit(f"[edge-sim] connect failed rc={rc}")

    def on_message(c, u, msg):
        print(f"[edge-sim] fog says: {msg.payload.decode()}")

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id="equipe12-edge-sim", protocol=mqtt.MQTTv311)
    c.username_pw_set("edge12", pw)
    c.on_connect = on_connect
    c.on_message = on_message
    c.connect(args.broker, args.port, keepalive=30)
    c.loop_start()

    print(f"[edge-sim] publishing every {args.interval}s "
          f"(scenario={args.scenario}). Ctrl+C to stop.")
    try:
        while True:
            hour = time.localtime().tm_hour
            t, h, l, occ = sensor_values(args.scenario, hour, rng)
            if hold > 0:
                m, hold = 1, hold - 1
            else:
                m = 1 if (occ and rng.random() < 0.8) else 0
                if m:
                    hold = 3
            if m:
                last_motion = time.time()
            mr = 1 if (m or time.time() - last_motion < 90) else 0
            e = edge_infer(l, m, mr)
            payload = json.dumps({"t": t, "h": h, "l": l, "m": m, "mr": mr,
                                  "e": e,
                                  "seq": seq, "up": int((time.time() - t0) * 1000)})
            c.publish(ROOT + "edge/capteurs", payload, qos=1)
            print(f"[edge-sim] {payload}")
            seq += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        c.loop_stop()
        c.disconnect()
        print("\n[edge-sim] stopped")

if __name__ == "__main__":
    main()
