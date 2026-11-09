#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
TOPIC_SENSORS = ROOT + "edge/capteurs"
TOPIC_STATUS = ROOT + "edge/status"
TOPIC_VERDICTS = ROOT + "fog/resultats"
TOPIC_MODEL = ROOT + "edge/commande/modele"
FEATURES = ["t", "h", "l", "m", "mr"]

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE / "data" / "sensors.db"
DEFAULT_MODEL = HERE / "model_fog.joblib"
DEFAULT_EDGE_MODEL = HERE.parent / "cloud" / "edge_model.json"
DEFAULT_CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"

L_ON = 1200
PLAUSIBLE = {"t": (-10.0, 60.0), "h": (0.0, 100.0), "l": (0, 4095)}
EDGE_OFFLINE_S = 7.5
MAX_OUTBOX = 20000
QUALITY_WINDOW = 2000
RETRAIN_BELOW = 0.80

def read_password(key, creds_file=None):
    if os.environ.get(key):
        return os.environ[key]
    path = Path(creds_file or os.environ.get("ECOBUILDING_AI_CRED_FILE")
                or DEFAULT_CRED_FILE)
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

def hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()

DB_LOCK = threading.Lock()
START_TS = time.time()
STATS = {"mqtt_ok": False, "broker": None, "n_rx": 0, "n_verdicts": 0,
         "n_probe": 0, "n_bad": 0, "last_verdict": None,
         "edge_last_ts": 0.0, "edge_last_seq": None, "edge_status": None}
DB = None
MODEL = None
EDGE_MODEL = None
CLOUD = None
MQTT_CLIENT = None
INFER_MODE = "local"

def open_database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute(
        """CREATE TABLE IF NOT EXISTS readings(
               id     INTEGER PRIMARY KEY AUTOINCREMENT,
               ts     REAL,      -- fog receive time (unix seconds)
               t      REAL,      -- temperature degC
               h      REAL,      -- humidity %
               l      INTEGER,   -- LDR raw ADC 0..4095
               m      INTEGER,   -- motion NOW (PIR instantaneous)
               mr     INTEGER,   -- motion RECENT (PIR in last 90 s, edge latch)
               e      INTEGER,   -- EDGE inference verdict (S3), -1 if absent
               seq    INTEGER,   -- edge message counter
               up     INTEGER,   -- edge uptime ms
               probe  INTEGER NOT NULL DEFAULT 0
           )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS verdicts(
               id     INTEGER PRIMARY KEY AUTOINCREMENT,
               ts     REAL,      -- fog verdict time (unix seconds)
               seq    INTEGER,   -- edge message counter this verdict answers
               occ    INTEGER,   -- fog verdict 0/1
               e      INTEGER,   -- edge verdict 0/1 (for agreement metrics)
               t      REAL, h REAL, l INTEGER, m INTEGER, mr INTEGER,
               lat_ms REAL,      -- fog-side processing latency (ms)
               probe  INTEGER NOT NULL DEFAULT 0,
               ver    TEXT       -- model version that produced the verdict
           )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS outbox(
               id      INTEGER PRIMARY KEY AUTOINCREMENT,
               ts      REAL,
               payload TEXT
           )"""
    )
    cols = [r[1] for r in db.execute("PRAGMA table_info(readings)")]
    if "probe" not in cols:
        db.execute("ALTER TABLE readings ADD COLUMN probe INTEGER NOT NULL DEFAULT 0")
    cols = [r[1] for r in db.execute("PRAGMA table_info(verdicts)")]
    if "probe" not in cols:
        db.execute("ALTER TABLE verdicts ADD COLUMN probe INTEGER NOT NULL DEFAULT 0")
    if "ver" not in cols:
        db.execute("ALTER TABLE verdicts ADD COLUMN ver TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_ts ON readings(ts)")
    db.commit()
    return db

class FogModel:

    def __init__(self, path, rules_only=False):
        self.path = Path(path)
        self.rules_only = rules_only
        self._lock = threading.Lock()
        self.estimator = None
        self.name = "rules-v1"
        self.version = "rules-v1"
        self.size = 0
        self.error = None
        self.reload()

    def reload(self):
        if self.rules_only:
            return False
        if not self.path.is_file():
            with self._lock:
                self.estimator, self.name, self.version = None, "rules-v1", "rules-v1"
            return False
        try:
            import joblib
            est = joblib.load(self.path)
            est.predict([[21.0, 50.0, 1000, 0, 0]])
            with self._lock:
                self.estimator = est
                self.name = type(est).__name__
                self.version = hash_file(self.path)[:12]
                self.size = self.path.stat().st_size
                self.error = None
            return True
        except Exception as exc:
            with self._lock:
                self.estimator, self.name, self.version = None, "rules-v1", "rules-v1"
                self.error = f"{type(exc).__name__}: {exc}"
            return False

    def predict(self, d):
        est, ver = self.estimator, self.version
        if est is not None:
            x = [[d["t"], d["h"], d["l"], d["m"], d["mr"]]]
            return int(est.predict(x)[0]), ver
        return (1 if (d["mr"] == 1 or d["l"] > L_ON) else 0), "rules-v1"

def decode_reading(d):
    if not isinstance(d, dict):
        return None, "not a JSON object"
    r = {}
    for k in ("t", "h"):
        v = d.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return None, f"missing or non-numeric '{k}'"
        r[k] = float(v)
    for k in ("l", "m"):
        v = d.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return None, f"missing or non-numeric '{k}'"
        r[k] = int(v)
    mr = d.get("mr")
    r["mr"] = int(mr) if isinstance(mr, (int, float)) and not isinstance(mr, bool) else r["m"]
    e = d.get("e", -1)
    r["e"] = int(e) if e in (0, 1) else -1
    for k, (lo, hi) in PLAUSIBLE.items():
        if not lo <= r[k] <= hi:
            return None, f"implausible {k}={r[k]} (outside [{lo}, {hi}])"
    if r["mr"] not in (0, 1):
        return None, f"implausible mr={r['mr']}"
    seq = d.get("seq", -1)
    r["seq"] = int(seq) if isinstance(seq, int) and not isinstance(seq, bool) else -1
    up = d.get("up", 0)
    r["up"] = int(up) if isinstance(up, int) and not isinstance(up, bool) else 0
    r["probe"] = 1 if (d.get("probe") == 1 or r["seq"] < 0) else 0
    return r, ""

def process_reading(d, client, cloud):
    t_recv = time.time()
    r, reason = decode_reading(d)
    if r is None:
        STATS["n_bad"] += 1
        print(f"[fog] rejected message ({reason}): {json.dumps(d)[:80]}")
        return
    if INFER_MODE == "cloud" and CLOUD is not None:
        occ, ver = CLOUD.predict_remote(r)
    else:
        occ, ver = MODEL.predict(r)
    lat_ms = (time.time() - t_recv) * 1000.0
    verdict = {
        "seq": r["seq"], "pred": "occupee" if occ else "vide", "occ": occ,
        "e": r["e"], "t": r["t"], "h": r["h"], "l": r["l"], "m": r["m"],
        "ts": int(time.time()),
        "mr": r["mr"], "lat_ms": round(lat_ms, 3), "ver": ver,
    }
    with DB_LOCK:
        DB.execute(
            "INSERT INTO readings(ts,t,h,l,m,mr,e,seq,up,probe) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (t_recv, r["t"], r["h"], r["l"], r["m"], r["mr"], r["e"], r["seq"], r["up"], r["probe"]),
        )
        DB.execute(
            "INSERT INTO verdicts(ts,seq,occ,e,t,h,l,m,mr,lat_ms,probe,ver) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), r["seq"], occ, r["e"], r["t"], r["h"], r["l"], r["m"],
             r["mr"], lat_ms, r["probe"], ver),
        )
        if cloud is not None:
            DB.execute("INSERT INTO outbox(ts,payload) VALUES (?,?)",
                       (time.time(), json.dumps(verdict)))
        DB.commit()
    client.publish(TOPIC_VERDICTS, json.dumps(verdict), qos=1)
    STATS["n_rx"] += 1
    STATS["n_verdicts"] += 1
    STATS["n_probe"] += r["probe"]
    STATS["last_verdict"] = verdict
    if not r["probe"]:
        STATS["edge_last_ts"] = t_recv
        STATS["edge_last_seq"] = r["seq"]
    tag = "probe " if r["probe"] else ""
    print(f"[fog] {tag}seq={r['seq']} t={r['t']}C h={r['h']}% l={r['l']} m={r['m']}"
          f" mr={r['mr']} e={r['e']} -> {verdict['pred']}")

def update_node_status(d, client):
    pass

def read_edge_model(path):
    pass

def send_edge_model(client, edge_model):
    pass

FATAL = threading.Event()

def on_connect(client, userdata, flags, reason_code, properties):
    pass

def on_disconnect(client, userdata, flags, reason_code, properties):
    pass

def on_message(client, userdata, msg):
    pass

class CloudLink:

    def __init__(self, base_url, poll_s, model_path, edge_model_path, on_new_edge_model):
        pass

    def _http(self, method, path, data=None, timeout=5):
        pass

    def _sender(self):
        pass

    def _cap_outbox(self):
        pass

    def pending(self):
        pass

    def _poller(self):
        pass

    def predict_remote(self, d):
        pass

    def start(self):
        pass

def apply_edge_model(em):
    pass

class ApiHandler(BaseHTTPRequestHandler):
    server_version = "equipe12-fog/2"

    def _send(self, obj, code=200, content_type="application/json; charset=utf-8"):
        pass

    def _n(self, q, default=20):
        pass

    def _probe_clause(self, q, prefix="", default="0"):
        pass

    def do_GET(self):
        pass

    def do_POST(self):
        pass

    def log_message(self, fmt, *args):
        pass

def quality():
    pass

def status_snapshot():
    pass

def export_csv(where):
    pass

def serve_api(port):
    pass

def connect_broker(client, host, port):
    pass

def main():
    pass

if __name__ == "__main__":
    main()
