#!/usr/bin/env python3
import argparse
import csv
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "sensors.db"
STEP_S = 2.5
WINDOW = int(900 / STEP_S)
COOLDOWN = 36
LAMP_ON = 1200

def room_occupied(scenario, rng, hour=12, noise=False):
    if scenario == 0:
        return False
    if scenario == 1:
        p = 0.70
    elif scenario == 2:
        p = 0.50
    else:
        p = 0.30
    if noise and hour < 6:
        p *= 0.85
    return rng.random() < p

def daylight(hour):
    d = max(0.0, 1 - abs(hour - 13) / 6.5)
    return 300 * d

def generate_rows(n_hours: int, seed: int = 12, noise: bool = False):
    pass

def main():
    pass

if __name__ == "__main__":
    main()
