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
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24, help="hours of simulated time")
    ap.add_argument("--out", default=str(Path(__file__).parent / "data" / "dataset.csv"))
    ap.add_argument("--seed", type=int, default=12,
                    help="fixes the RNG and rotates the first scenario (E8 "
                         "reproducibility); the scenario changes every 3 h, so "
                         "runs shorter than 12 h see only part of the cycle")
    ap.add_argument("--noise", action="store_true",
                    help="inject realistic faults (PIR dropouts, stuck sensor, "
                         "label flips) so the models genuinely differ")
    ap.add_argument("--into-db", action="store_true",
                    help="also insert into the real readings table (no labels there)")
    args = ap.parse_args()

    rows = generate_rows(args.hours, args.seed, args.noise)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "t", "h", "l", "m", "mr", "seq", "up", "occupied"])
        w.writerows(rows)
    print(f"[synth] wrote {len(rows)} rows -> {out}"
          + ("  (noise-injected)" if args.noise else "  (noiseless)"))
    n_occ = sum(r[-1] for r in rows)
    print(f"[synth] labels: {n_occ} occupied / {len(rows)-n_occ} empty"
          f" ({n_occ/len(rows)*100:.0f}% / {(len(rows)-n_occ)/len(rows)*100:.0f}%)")

    if args.into_db:
        db = sqlite3.connect(DB_PATH)
        db.executemany(
            "INSERT INTO readings(ts,t,h,l,m,mr,seq,up) VALUES (?,?,?,?,?,?,?,?)",
            [r[:-1] for r in rows],
        )
        db.commit()
        print(f"[synth] also inserted {len(rows)} rows into {DB_PATH}")

if __name__ == "__main__":
    main()
