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
    pass

def main():
    pass

if __name__ == "__main__":
    main()
