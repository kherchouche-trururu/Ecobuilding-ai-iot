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
    rng = random.Random(seed)
    start = datetime(2026, 12, 1, 0, 0, 0)
    rows = []
    last_motion = -10**9
    lamp_on = False
    was_occupied = False
    sequence = 0
    stuck_light = None

    n_steps = int(n_hours * 3600 / STEP_S)
    scenario_offset = seed % 4
    for i in range(n_steps):
        timestamp = start + timedelta(seconds=i * STEP_S)
        hour = timestamp.hour + timestamp.minute / 60
        scenario = ((int(i * STEP_S) // 10800) + scenario_offset) % 4

        if i % WINDOW == 0:
            occupied = room_occupied(scenario, rng, hour, noise)
            if occupied:
                dark_p = 0.10 if noise else 0.00
                lamp_on = rng.random() < (0.90 if hour < 6 or hour > 19 else 0.97)
                if noise and rng.random() < dark_p:
                    lamp_on = False
            elif was_occupied:
                pass
            else:
                lamp_on = scenario == 0 and 18 <= hour <= 23
            was_occupied = occupied

        if occupied and (i - last_motion < 4 or rng.random() < 0.8):
            last_motion = i
        if noise and occupied and rng.random() < 0.12 and i - last_motion >= 4:
            pass
        motion = 1 if i - last_motion < 4 else 0
        recent_motion = 1 if i - last_motion <= COOLDOWN else 0

        base_t = 20 + 3 * max(0, (hour - 6) * (20 - hour)) / 56.0
        temperature = base_t + (1.2 if occupied else 0) + rng.gauss(0, 0.15)
        humidity = 55 - (temperature - 20) * 1.8 + (2.5 if occupied else 0) + rng.gauss(0, 1.0)
        humidity = max(15, min(95, humidity))

        lum = daylight(hour) + (2300 if lamp_on else 0) + rng.gauss(0, 40)
        light_level = int(max(0, min(4095, lum)))
        if noise and rng.random() < 0.01:
            if stuck_light is not None:
                light_level = stuck_light
            stuck_light = light_level
        else:
            stuck_light = None

        occ_label = 1 if (recent_motion or light_level > LAMP_ON) else 0
        if noise and rng.random() < 0.02:
            occ_label = 1 - occ_label

        rows.append((timestamp.timestamp(), round(temperature, 1), round(humidity, 1), light_level, motion, recent_motion,
                     sequence, int(timestamp.timestamp() * 1000) % 100000, occ_label))
        sequence += 1
    return rows

def main():
    pass

if __name__ == "__main__":
    main()
