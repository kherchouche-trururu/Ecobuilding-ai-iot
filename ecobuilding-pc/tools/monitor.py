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
    pass

def main():
    pass

if __name__ == "__main__":
    main()
