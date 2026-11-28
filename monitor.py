#!/usr/bin/env python3
import argparse
import csv
import datetime
import json
import os
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"
CSV_PATH = Path(__file__).resolve().parent / "log.csv"

def read_password(key):
    if os.environ.get(key):
        return os.environ[key]
    if CRED_FILE.is_file():
        for line in CRED_FILE.read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    args = ap.parse_args()

    pw = read_password("FOG_PW")
    state = {"last": None, "verdict": None}

    def show():
        r, v = state["last"], state["verdict"]
        line = (f"\r{datetime.datetime.now():%H:%M:%S} | "
                f"t={r['t']:5.1f}C h={r['h']:5.1f}% l={r['l']:4d} m={r['m']} | "
                f"verdict: {v['pred'] if v else '...'}")
        print(line.ljust(100), end="", flush=True)

    def on_connect(c, u, f, rc, props=None):
        if rc == 0:
            c.subscribe(ROOT + "#", qos=1)
            print(f"[dash] connected, listening on {ROOT}# ...")
        else:
            raise SystemExit(f"[dash] connect failed rc={rc}")

    def on_message(c, u, msg):
        try:
            d = json.loads(msg.payload)
        except json.JSONDecodeError:
            return
        if msg.topic.endswith("edge/capteurs"):
            state["last"] = d
            with CSV_PATH.open("a", newline="") as f:
                csv.writer(f).writerow(
                    [datetime.datetime.now().isoformat(timespec="seconds"),
                     d.get("t"), d.get("h"), d.get("l"), d.get("m"),
                     d.get("mr", ""), d.get("seq")])
        elif msg.topic.endswith("fog/resultats"):
            state["verdict"] = d
        show()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id="equipe12-dash", protocol=mqtt.MQTTv311)
    c.username_pw_set("fog12", pw)
    c.on_connect = on_connect
    c.on_message = on_message
    c.connect(args.broker, args.port, keepalive=30)
    c.loop_forever()

if __name__ == "__main__":
    main()
