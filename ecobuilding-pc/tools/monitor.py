#!/usr/bin/env python3
import argparse
import csv
import datetime
import json
import os
import sys
import threading
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
TOPIC_SENSORS = ROOT + "edge/capteurs"
TOPIC_STATUS = ROOT + "edge/status"
TOPIC_VERDICTS = ROOT + "fog/resultats"
TOPIC_MODEL = ROOT + "edge/commande/modele"
DEFAULT_CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"
CSV_PATH = Path(__file__).resolve().parent / "log.csv"

CSV_HEADER = ["iso_ts", "t", "h", "l", "m", "mr", "e", "seq"]
LAST = {}
LOCK = threading.Lock()

def read_password(key, creds_file=None):
    if os.environ.get(key):
        return os.environ[key]
    path = Path(creds_file or os.environ.get("ECOBUILDING_AI_CRED_FILE")
                or DEFAULT_CRED_FILE)
    if path.is_file():
        for line_ in path.read_text().splitlines():
            line_ = line_.strip()
            if line_.startswith(key + "="):
                return line_.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

def line(kind, text):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {kind:9s} {text}", flush=True)

def on_connect(c, u, f, rc, props=None):
    if rc == 0:
        c.subscribe(ROOT + "#", qos=1)
        line("connect", f"connected, listening on {ROOT}# ...")
    else:
        hint = " (5 = not authorised: check FOG_PW in broker.env)" if rc == 5 else ""
        line("connect", f"FAILED rc={rc}{hint} - retrying...")
        if rc in (4, 5):
            os._exit(1)

def on_disconnect(c, u, f, rc, props=None):
    line("connect", "broker connection lost - reconnecting...")

def on_message(c, u, msg):
    try:
        d = json.loads(msg.payload)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return
    now = datetime.datetime.now().isoformat(timespec="seconds")
    if msg.topic == TOPIC_SENSORS:
        with LOCK:
            LAST[d.get("seq")] = d
            if len(LAST) > 500:
                for k in sorted(LAST)[:-250]:
                    del LAST[k]
        line("capteurs",
             f"t={d.get('t', float('nan')):5.1f}C h={d.get('h', float('nan')):5.1f}% "
             f"l={d.get('l', -1):4d} m={d.get('m')} mr={d.get('mr')} "
             f"e={d.get('e')} seq={d.get('seq')}"
             + (" [probe]" if d.get("probe") else ""))
        if d.get("probe") == 1:
            return
        header_needed = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
        with CSV_PATH.open("a", newline="") as f:
            w = csv.writer(f)
            if header_needed:
                w.writerow(CSV_HEADER)
            w.writerow([now, d.get("t"), d.get("h"), d.get("l"), d.get("m"),
                        d.get("mr", ""), d.get("e", ""), d.get("seq", "")])
    elif msg.topic == TOPIC_VERDICTS:
        r = LAST.pop(d.get("seq"), None)
        edge = f", edge said {d.get('e')}" if d.get("e") in (0, 1) else ""
        agree = ""
        if r is not None and d.get("e") in (0, 1):
            agree = "" if r.get("e") == d.get("e") else "  <-- EDGE/FOG DISAGREE"
        line("verdict",
             f"seq={d.get('seq')} -> {d.get('pred')} (occ={d.get('occ')}{edge})"
             f"{agree}")
    elif msg.topic == TOPIC_STATUS:
        line("status", json.dumps(d))
    elif msg.topic == TOPIC_MODEL:
        line("modele", f"edge model update published: {json.dumps(d)}")

def main():
    ap = argparse.ArgumentParser(description="EcoBuilding AI terminal dashboard (5.2)")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--client-id", default="equipe12-dash")
    ap.add_argument("--creds", default=None,
                    help="credentials file (default ~/.ecobuilding-ai/broker.env)")
    ap.add_argument("--csv", default=None,
                    help="CSV log path (default tools/log.csv next to this script)")
    args = ap.parse_args()
    if args.csv:
        global CSV_PATH
        CSV_PATH = Path(args.csv)

    pw = read_password("FOG_PW", args.creds)
    if not pw:
        sys.exit(f"No password found for fog12.\n"
                 f"Put 'FOG_PW=...' in {args.creds or DEFAULT_CRED_FILE} (or export FOG_PW).")

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id=args.client_id, protocol=mqtt.MQTTv311)
    c.username_pw_set("fog12", pw)
    c.reconnect_delay_set(min_delay=1, max_delay=15)
    c.on_connect = on_connect
    c.on_disconnect = on_disconnect
    c.on_message = on_message
    print(f"[dash] connecting to {args.broker}:{args.port} (CSV log: {CSV_PATH})")
    try:
        c.connect(args.broker, args.port, keepalive=30)
    except OSError as exc:
        sys.exit(f"[dash] broker {args.broker}:{args.port} unreachable ({exc}) - "
                 "is the broker started?")
    try:
        c.loop_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            c.disconnect()
        except Exception:
            pass
        print("\n[dash] stopped")

if __name__ == "__main__":
    main()
