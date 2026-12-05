#!/usr/bin/env python3
import argparse
import csv
import json
import statistics
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"
CSV_OUT = Path(__file__).resolve().parent / "latency_results.csv"

def read_password(key):
    import os
    if os.environ.get(key):
        return os.environ[key]
    if CRED_FILE.is_file():
        for line in CRED_FILE.read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return ""

def main():
    ap = argparse.ArgumentParser(description="Edge->Fog RTT measurement (F.7)")
    ap.add_argument("--n", type=int, default=100, help="number of repetitions")
    ap.add_argument("--interval", type=float, default=0.3,
                    help="seconds between probes")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    args = ap.parse_args()

    pw = read_password("EDGE_PW")
    pending = {}
    rtts = []
    lock = threading.Lock()
    seq0 = 900000

    def on_connect(c, u, f, rc, props=None):
        if rc != 0:
            raise SystemExit(f"[lat] connect failed rc={rc}")
        c.subscribe(ROOT + "fog/resultats", qos=1)

    def on_message(c, u, msg):
        try:
            d = json.loads(msg.payload)
        except json.JSONDecodeError:
            return
        with lock:
            t0 = pending.pop(d.get("seq"), None)
            if t0 is not None:
                rtts.append(time.time() - t0)

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id="equipe12-latency", protocol=mqtt.MQTTv311)
    c.username_pw_set("edge12", pw)
    c.on_connect = on_connect
    c.on_message = on_message
    c.connect(args.broker, args.port, keepalive=30)
    c.loop_start()

    print(f"[lat] probing {args.n} round-trips to {args.broker} "
          f"(every {args.interval}s)...")
    n_done = 0
    try:
        for i in range(args.n):
            seq = seq0 + i
            probe = json.dumps({"t": 21.0, "h": 50.0, "l": 1500, "m": 0,
                                "mr": 0, "probe": 1, "seq": seq, "up": 0})
            with lock:
                pending[seq] = time.time()
            c.publish(ROOT + "edge/capteurs", probe, qos=1)
            time.sleep(args.interval)
            n_done = i + 1
    except KeyboardInterrupt:
        print("[lat] interrupted")

    time.sleep(2.0)
    c.loop_stop()
    c.disconnect()

    if not rtts:
        raise SystemExit("[lat] no verdicts received - is service.py running?")

    ms = sorted(r * 1000.0 for r in rtts)
    mean = statistics.fmean(ms)
    std = statistics.pstdev(ms)
    p95 = ms[max(0, int(len(ms) * 0.95) - 1)]
    print(f"\n== Edge -> Fog round-trip ({len(ms)}/{n_done} answered) ==")
    print(f"  mean : {mean:8.1f} ms")
    print(f"  std  : {std:8.1f} ms")
    print(f"  min  : {ms[0]:8.1f} ms")
    print(f"  p95  : {p95:8.1f} ms")
    print(f"  max  : {ms[-1]:8.1f} ms")

    with CSV_OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["probe", "rtt_ms"])
        for i, v in enumerate(ms):
            w.writerow([i + 1, f"{v:.2f}"])
    print(f"[lat] per-probe CSV written to {CSV_OUT}")
    print("[lat] label these values [M] (network+fog) / [I] (edge on PC), F.7")

if __name__ == "__main__":
    main()
