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
    pass

def main():
    pass

if __name__ == "__main__":
    main()
