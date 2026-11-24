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
    pass

def line(kind, text):
    pass

def on_connect(c, u, f, rc, props=None):
    pass

def on_disconnect(c, u, f, rc, props=None):
    pass

def on_message(c, u, msg):
    pass

def main():
    pass

if __name__ == "__main__":
    main()
