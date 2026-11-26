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

def room_occupied(scenario, rng):
    pass

def daylight(hour):
    pass

def generate_rows(n_hours: int, seed: int = 12):
    pass

def main():
    pass

if __name__ == "__main__":
    main()
