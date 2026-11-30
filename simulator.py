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
    pass

if __name__ == "__main__":
    main()
