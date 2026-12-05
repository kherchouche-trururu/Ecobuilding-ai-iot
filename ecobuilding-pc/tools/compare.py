#!/usr/bin/env python3
import argparse
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import paho.mqtt.client as mqtt

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
FOG_DIR = PKG / "fog"
CLOUD_DIR = PKG / "cloud"
DEFAULT_CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"
OUT_CSV = CLOUD_DIR / "models" / "comparative.csv"
OUT_MD = CLOUD_DIR / "models" / "comparative.md"
MSG_PER_MIN = 24
HTTP_OVERHEAD_B = 450

ENERGY = {"I_ACTIVE_MA": 45.0, "T_ACTIVE_MS": 30.0, "T_CYCLE_S": 2.5,
          "I_RADIO_MA": 130.0, "T_FRAME_MS": 10.0,
          "I_MODEM_MA": 20.0, "I_LIGHT_MA": 0.8}

def estimate_energy():
    power = ENERGY
    active = power["I_ACTIVE_MA"] * power["T_ACTIVE_MS"] / 1000.0
    frame = power["I_RADIO_MA"] * power["T_FRAME_MS"] / 1000.0
    cycle_seconds = power["T_CYCLE_S"]
    status_every = 300.0
    frames_sync = 2 * cycle_seconds / status_every
    edge_charge = active + frames_sync * frame + power["I_LIGHT_MA"] * cycle_seconds
    radio_charge = active + 2 * frame + power["I_MODEM_MA"] * cycle_seconds
    edge_current, radio_current = edge_charge / cycle_seconds, radio_charge / cycle_seconds
    return {"S3": {"mA": edge_current, "mAh_day": edge_current * 24,
                   "why": "off between samples (light sleep), 1 status sync / 5 min"},
            "S2": {"mA": radio_current, "mAh_day": radio_current * 24,
                   "why": "kept associated, 1 publish + 1 verdict per sample"},
            "S1": {"mA": radio_current, "mAh_day": radio_current * 24,
                   "why": "same as S2 for the node (cloud leg is on the fog)"}}

def read_password(key):
    if os.environ.get(key):
        return os.environ[key]
    f = DEFAULT_CRED_FILE
    if f.is_file():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return ""

def get_json(url, timeout=8):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())

def wait_for_server(url, deadline_s=25):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            if get_json(url).get("ok"):
                return True
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(0.4)
    return False

class Prober:

    def __init__(self, host, port, n, interval):
        self.host, self.port, self.n, self.interval = host, port, n, interval
        self.pending = {}
        self.results = []
        self.lock = threading.Lock()
        self.client = None
        self.payload_up = None
        self.payload_down = None

    def _on_message(self, c, u, msg):
        try:
            d = json.loads(msg.payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        with self.lock:
            t0 = self.pending.pop(d.get("seq"), None)
            if t0 is not None:
                self.results.append(((time.time() - t0) * 1000.0,
                                     d.get("lat_ms"), d.get("ver"), d.get("occ")))
                self.payload_down = len(msg.payload)

    def run(self):
        pw = read_password("EDGE_PW")
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="equipe12-bench")
        c.username_pw_set("edge12", pw)
        c.on_message = self._on_message
        c.connect(self.host, self.port, keepalive=30)
        c.loop_start()
        c.subscribe("m2i2a/equipe12/fog/resultats", qos=1)
        time.sleep(0.5)
        seq0 = 950000
        sent = 0
        try:
            for i in range(self.n):
                seq = seq0 + i
                payload = json.dumps({"t": 21.0, "h": 50.0, "l": 1500, "m": 0,
                                      "mr": 0, "e": 0, "probe": 1,
                                      "seq": seq, "up": 0},
                                     separators=(",", ":"))
                self.payload_up = len(payload)
                with self.lock:
                    self.pending[seq] = time.time()
                c.publish("m2i2a/equipe12/edge/capteurs", payload, qos=1)
                sent += 1
                time.sleep(self.interval)
            time.sleep(2.0)
        finally:
            c.loop_stop()
            c.disconnect()
        with self.lock:
            got = list(self.results)
        return sent, got

def latency_stats(values):
    if not values:
        return {"n": 0}
    ms = sorted(values)
    return {"n": len(ms), "mean": round(statistics.fmean(ms), 1),
            "std": round(statistics.pstdev(ms), 1), "min": round(ms[0], 1),
            "p95": round(ms[max(0, int(len(ms) * 0.95) - 1)], 1),
            "max": round(ms[-1], 1)}

def time_edge_rules():
    import random
    rng = random.Random(7)
    em = json.loads((CLOUD_DIR / "edge_model.json").read_text())
    t0 = time.perf_counter()
    n = 2000
    for _ in range(n):
        l, m, mr = rng.randrange(0, 4096), rng.randint(0, 1), rng.randint(0, 1)
        score = em["bias"]
        if l > em["l_hi"]:
            score -= em["l_w"]
        if m:
            score -= em["m_w"]
        if mr:
            score -= em["mr_w"]
        occ = 1 if score <= 0 else 0
    dt = (time.perf_counter() - t0) / n * 1e6
    return dt, occ is not None

def main():
    ap = argparse.ArgumentParser(description="EcoBuilding AI comparative bench (7.1/7.2)")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--n", type=int, default=30, help="probes per scenario (>=30)")
    ap.add_argument("--interval", type=float, default=0.3)
    ap.add_argument("--fog-port", type=int, default=18000)
    ap.add_argument("--cloud-port", type=int, default=18001)
    ap.add_argument("--keep", action="store_true", help="keep temp files for inspection")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="ecobuilding-bench-"))
    print(f"[bench] temp workspace: {tmp}")

    model = FOG_DIR / "model_fog.joblib"
    if not model.is_file():
        sys.exit("[bench] fog/model_fog.joblib missing - run cloud/train.py first")

    us3, _ = time_edge_rules()
    print(f"[bench] S3 edge EM inference: {us3:.1f} us [I] (PC, same arithmetic as the sketch)")

    fog_log = (tmp / "fog-s2.log").open("w")
    fog = subprocess.Popen(
        [sys.executable, "-u", str(FOG_DIR / "service.py"),
         "--broker", args.broker, "--port", str(args.port),
         "--api-port", str(args.fog_port), "--db", str(tmp / "s2.db"),
         "--model", str(model)],
        stdout=fog_log, stderr=subprocess.STDOUT)
    try:
        if not wait_for_server(f"http://127.0.0.1:{args.fog_port}/api/health"):
            sys.exit("[bench] fog (S2) did not come up - see " + str(tmp))
        prober = Prober(args.broker, args.port, args.n, args.interval)
        sent2, got2 = prober.run()
    finally:
        fog.terminate()
        try:
            fog.wait(timeout=8)
        except subprocess.TimeoutExpired:
            fog.kill()
        fog_log.close()
    s2 = latency_stats([r[0] for r in got2])
    print(f"[bench] S2 fog RTT: {sent2} sent, {s2.get('n', 0)} answered -> {s2}")

    cloud_log = (tmp / "cloud.log").open("w")
    cloud = subprocess.Popen(
        [sys.executable, "-u", str(CLOUD_DIR / "server.py"),
         "--port", str(args.cloud_port), "--db", str(tmp / "cloud.db"),
         "--model", str(CLOUD_DIR / "models" / "model_fog.joblib")],
        stdout=cloud_log, stderr=subprocess.STDOUT)
    fog_log = (tmp / "fog-s1.log").open("w")
    fog = subprocess.Popen(
        [sys.executable, "-u", str(FOG_DIR / "service.py"),
         "--broker", args.broker, "--port", str(args.port),
         "--api-port", str(args.fog_port), "--db", str(tmp / "s1.db"),
         "--model", str(model), "--infer-mode", "cloud",
         "--cloud-url", f"http://127.0.0.1:{args.cloud_port}"],
        stdout=fog_log, stderr=subprocess.STDOUT)
    s1 = {}
    fallback = {"n": 0, "ok": False}
    try:
        if not wait_for_server(f"http://127.0.0.1:{args.fog_port}/api/health"):
            sys.exit("[bench] fog (S1) did not come up - see " + str(tmp))
        wait_for_server(f"http://127.0.0.1:{args.cloud_port}/api/health")
        prober = Prober(args.broker, args.port, args.n, args.interval)
        sent1, got1 = prober.run()
        s1 = latency_stats([r[0] for r in got1])
        vers1 = {}
        for r in got1:
            vers1[r[2]] = vers1.get(r[2], 0) + 1
        cloud_used = any(v and v.startswith("cloud:") for v in vers1)
        if not cloud_used:
            sys.exit("[bench] S1 probes were NOT served by the cloud (versions="
                     f"{vers1}) - check that cloud/models/model_fog.joblib loads. "
                     "The fallback masked the scenario, refusing to report.")
        cloud_stats = get_json(f"http://127.0.0.1:{args.cloud_port}/api/predict/stats")
        print(f"[bench] S1 cloud RTT: {sent1} sent, {s1.get('n', 0)} answered -> {s1}")
        print(f"[bench] S1 verdict versions: {vers1}")
        print(f"[bench] S1 cloud-side inference: {cloud_stats.get('mean_proc_ms')} ms/call "
              f"({cloud_stats.get('model')} v={cloud_stats.get('version')}, n={cloud_stats.get('n')})")

        cloud.kill()
        cloud.wait(timeout=8)
        prober = Prober(args.broker, args.port, 6, args.interval)
        sentf, gotf = prober.run()
        vers = {r[2] for r in gotf}
        fallback = {"n": len(gotf), "ok": sentf > 0 and len(gotf) >= sentf - 1
                    and any(v and v.startswith("local-fallback") for v in vers)}
        print(f"[bench] S1 cloud crashed: {sentf} sent, {len(gotf)} answered, "
              f"versions={vers} -> fallback {'OK' if fallback['ok'] else 'PROBLEM'}")
    finally:
        for p in (fog, cloud):
            p.terminate()
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
        fog_log.close()
        cloud_log.close()

    up_bytes = Prober.payload_up_default = 88
    down_bytes = 150
    try:
        down_bytes = len(json.dumps({"seq": 950000, "pred": "occupee", "occ": 1, "e": 0,
                                 "t": 21.0, "h": 50.0, "l": 1500, "m": 0,
                                 "ts": 1764000000, "mr": 0,
                                 "lat_ms": 1.0, "ver": "em-1c6e5342"},
                                separators=(",", ":")))
    except Exception:
        pass
    em_size = (CLOUD_DIR / "edge_model.json").stat().st_size
    fog_size = model.stat().st_size
    quality = {}
    res_csv = CLOUD_DIR / "models" / "results.csv"
    if res_csv.is_file():
        for row in csv.DictReader(res_csv.open()):
            quality[row["layer"]] = row

    rows = [
        {"scenario": "S3 tout-Edge (EM in the node)",
         "decision_latency_ms": round(us3 / 1000.0, 4),
         "latency_label": "[I] (simulated node; firmware order: ~1 us)",
         "network_up_B_min": 0, "network_down_B_min": 0,
         "model_size_B": em_size,
         "model_quality_f1": (quality.get("S3-edge (EM, 5 integers)", {}) or {}).get("f1", ""),
         "robustness": "broker down: keeps deciding + buffers 240 samples (10 min) [M]; "
                       "no dependency on fog/cloud"},
        {"scenario": "S2 Fog (model_fog.joblib in the fog)",
         "decision_latency_ms": s2.get("mean", ""),
         "latency_label": f"[M] RTT edge->fog->edge, std {s2.get('std', '-')} ms, "
                          f"p95 {s2.get('p95', '-')} ms (n={s2.get('n', 0)})",
         "network_up_B_min": up_bytes * MSG_PER_MIN,
         "network_down_B_min": down_bytes * MSG_PER_MIN,
         "model_size_B": fog_size,
         "model_quality_f1": (quality.get("S1-cloud-advanced (forest 100x8)", {}) or {}).get("f1", ""),
         "robustness": "broker down: fog keeps its data; edge buffers [M]; "
                       "cloud down: no impact (decision is local) [M]"},
        {"scenario": "S1 tout-Cloud (fog relays to the Cloud API)",
         "decision_latency_ms": s1.get("mean", ""),
         "latency_label": f"[M] RTT edge->fog->cloud->fog->edge, std {s1.get('std', '-')} ms, "
                          f"p95 {s1.get('p95', '-')} ms (n={s1.get('n', 0)})",
         "network_up_B_min": (up_bytes * MSG_PER_MIN)
                             + ((down_bytes + HTTP_OVERHEAD_B) * MSG_PER_MIN),
         "network_down_B_min": (down_bytes * MSG_PER_MIN)
                               + ((90 + HTTP_OVERHEAD_B) * MSG_PER_MIN),
         "model_size_B": fog_size,
         "model_quality_f1": (quality.get("S1-cloud-advanced (forest 100x8)", {}) or {}).get("f1", ""),
         "robustness": f"cloud down: fog falls back to its local model, verdicts continue "
                       f"({fallback['n']}/6 answered during the crash) "
                       + ("[M]" if fallback["ok"] else "[PROBLEM - re-run]")},
    ]

    OUT_CSV.parent.mkdir(exist_ok=True)
    with OUT_CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    md = ["# EcoBuilding AI - comparative study S1/S2/S3 (task 7.2)",
          "",
          f"Measured {time.strftime('%Y-%m-%d %H:%M')} on {args.broker}:{args.port}, "
          f"{args.n} probes per scenario (probe protocol, Annexe F.7).",
          "", "| Metric | S3 tout-Edge | S2 Fog | S1 tout-Cloud |",
          "|---|---|---|---|"]
    r3, r2, r1 = rows
    md.append(f"| Decision latency | {r3['decision_latency_ms']} ms {r3['latency_label']} "
              f"| {r2['decision_latency_ms']} ms {r2['latency_label']} "
              f"| {r1['decision_latency_ms']} ms {r1['latency_label']} |")
    md.append(f"| Network volume | 0 B/min | up {r2['network_up_B_min']} B/min, "
              f"down {r2['network_down_B_min']} B/min | up {r1['network_up_B_min']} B/min, "
              f"down {r1['network_down_B_min']} B/min |")
    md.append(f"| Model on the layer | EM, {r3['model_size_B']} B [M] "
              f"| joblib, {r2['model_size_B'] // 1024} Ko [M] "
              f"| joblib, {r1['model_size_B'] // 1024} Ko [M] |")
    md.append(f"| Model quality (test F1) | {r3['model_quality_f1']} [M] "
              f"| {r2['model_quality_f1']} [M] | {r1['model_quality_f1']} [M] |")
    md.append(f"| Robustness | {r3['robustness']} | {r2['robustness']} | {r1['robustness']} |")
    md.append("| Energy (node) | see below [E] | see below [E] | see below [E] |")
    md.append("| Cost (infra) | 0 DA (existing PC/VM) [E] | 0 DA [E] | 0 DA (free tier) [E] |")
    energy = estimate_energy()
    for row in rows:
        key = {"S3": "S3", "S2": "S2", "S1": "S2"}[row["scenario"][:2]]
        row["node_mA_avg"] = energy[key]["mA"]
        row["node_mAh_day"] = energy[key]["mAh_day"]

    md += ["", "## Energy estimate of the node [E]", "",
           "Not measurable in simulation (Annexe F.1): estimated with the",
           "F.7 formula  I_avg = (I_active x t_active + I_radio x t_radio + "
           "I_sleep x t_sleep) / T_cycle,",
           "typical ESP32 datasheet values, assumptions:", "",
           f"- I_active = {ENERGY['I_ACTIVE_MA']} mA for {ENERGY['T_ACTIVE_MS']} ms per sample "
           f"(CPU + DHT22 polling), T_cycle = {ENERGY['T_CYCLE_S']} s",
           f"- I_radio = {ENERGY['I_RADIO_MA']} mA for {ENERGY['T_FRAME_MS']} ms per MQTT frame "
           "exchanged (publish QoS 1, or verdict received)",
           f"- I_modem = {ENERGY['I_MODEM_MA']} mA while Wi-Fi stays associated (modem-sleep); "
           f"I_light = {ENERGY['I_LIGHT_MA']} mA in light sleep (radio off, RTC wake-up)", "",
           "| Scenario | Radio use of the node | I_avg | mAh/day | vs S2 |",
           "|---|---|---|---|---|"]
    for key, label in (("S3", "S3 tout-Edge"), ("S2", "S2 Fog"), ("S1", "S1 tout-Cloud")):
        e = energy[key]
        md.append(f"| {label} | {e['why']} | {e['mA']:.1f} mA | {e['mAh_day']:.0f} | "
                  f"x{energy['S2']['mAh_day'] / e['mAh_day']:.1f} |")
    md += ["", "The node draws the same current in S2 and S1 (the cloud leg is on the",
           "fog, not on the node): what the Edge placement buys is the ability to",
           "switch the radio off between decisions.", ""]
    OUT_MD.write_text("\n".join(md), encoding="utf-8")

    print("\n[bench] ===== comparative table (see report section 6) =====")
    print("\n".join(md[6:14]))
    print(f"\n[bench] written: {OUT_CSV}")
    print(f"[bench] written: {OUT_MD}")
    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print(f"[bench] temp files kept: {tmp}")

if __name__ == "__main__":
    main()
