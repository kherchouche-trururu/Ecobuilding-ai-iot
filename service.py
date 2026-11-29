#!/usr/bin/env python3
import argparse
import json
import os
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
DB_PATH = Path(__file__).resolve().parent / "data" / "sensors.db"
CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"

def read_credentials():
    creds = {}
    if CRED_FILE.is_file():
        for line in CRED_FILE.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                creds[k.strip()] = v.strip()
    return creds

CREDS = read_credentials()
EDGE_PW = os.environ.get("EDGE_PW", CREDS.get("EDGE_PW", ""))
FOG_PW = os.environ.get("FOG_PW", CREDS.get("FOG_PW", ""))

def init_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, check_same_thread=False)
    db.execute(
        """CREATE TABLE IF NOT EXISTS readings(
               id     INTEGER PRIMARY KEY AUTOINCREMENT,
               ts     REAL,      -- fog receive time (unix seconds)
               t      REAL,      -- temperature degC
               h      REAL,      -- humidity %
               l      INTEGER,   -- LDR raw ADC 0..4095
               m      INTEGER,   -- motion NOW (PIR instantaneous)
               mr     INTEGER,   -- motion RECENT (PIR in last 90 s, edge latch)
               e      INTEGER,   -- EDGE inference verdict (S1), -1 if absent
               seq    INTEGER,   -- edge message counter
               up     INTEGER    -- edge uptime ms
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
               lat_ms REAL       -- fog-side processing latency (ms)
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_ts ON readings(ts)")
    db.commit()
    return db

DB = init_database()
DB_LOCK = threading.Lock()
START_TS = time.time()
STATS = {"mqtt_ok": False, "broker": None, "n_rx": 0, "n_verdicts": 0,
         "last_verdict": None}

try:
    import joblib

    MODEL = joblib.load(Path(__file__).resolve().parent / "model_fog.joblib")
    print(f"[fog] model_fog.joblib loaded: {type(MODEL).__name__}")
except Exception:
    MODEL = None
    print("[fog] no model_fog.joblib yet - using the rule-based predictor")

def predict(d: dict) -> dict:
    mr = d.get("mr", d.get("m", 0))
    if MODEL is not None:
        x = [[d["t"], d["h"], d["l"], d["m"], mr]]
        occ = int(MODEL.predict(x)[0])
        return {"pred": "occupee" if occ else "vide", "occ": occ}
    occ = 1 if (mr == 1 or d["l"] > 2000) else 0
    return {"pred": "occupee" if occ else "vide", "occ": occ}

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print(f"[fog] connected, subscribing {ROOT}#")
        client.subscribe(ROOT + "#", qos=1)
        STATS["mqtt_ok"] = True
    else:
        print(f"[fog] connect failed, reason_code={reason_code}")
        sys.exit(1)

def on_disconnect(client, userdata, flags, reason_code, properties):
    STATS["mqtt_ok"] = False

def on_message(client, userdata, msg):
    try:
        d = json.loads(msg.payload)
    except json.JSONDecodeError:
        print(f"[fog] bad json on {msg.topic}: {msg.payload[:60]!r}")
        return

    if msg.topic.endswith("edge/capteurs"):
        t_recv = time.time()
        e_verdict = d.get("e", -1)
        with DB_LOCK:
            DB.execute(
                "INSERT INTO readings(ts,t,h,l,m,mr,e,seq,up) VALUES (?,?,?,?,?,?,?,?,?)",
                (t_recv, d["t"], d["h"], d["l"], d["m"], d.get("mr", d["m"]),
                 e_verdict, d.get("seq", -1), d.get("up", 0)),
            )
            DB.commit()
        verdict = predict(d)
        lat_ms = (time.time() - t_recv) * 1000.0
        out = json.dumps(
            {
                "seq": d.get("seq", -1),
                "pred": verdict["pred"],
                "occ": verdict["occ"],
                "e": e_verdict,
                "t": d["t"],
                "h": d["h"],
                "l": d["l"],
                "m": d["m"],
                "ts": int(time.time()),
            }
        )
        with DB_LOCK:
            DB.execute(
                "INSERT INTO verdicts(ts,seq,occ,e,t,h,l,m,mr,lat_ms) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (time.time(), d.get("seq", -1), verdict["occ"], e_verdict,
                 d["t"], d["h"], d["l"], d["m"], d.get("mr", d["m"]), lat_ms),
            )
            DB.commit()
        client.publish(ROOT + "fog/resultats", out, qos=1)
        STATS["n_rx"] += 1
        STATS["n_verdicts"] += 1
        STATS["last_verdict"] = out
        print(f"[fog] seq={d.get('seq')} t={d['t']}C h={d['h']}% l={d['l']} m={d['m']}"
              f" mr={d.get('mr', '?')} e={e_verdict} -> {verdict['pred']}")
    elif msg.topic.endswith("edge/status"):
        print(f"[edge-status] {d}")

class ApiHandler(BaseHTTPRequestHandler):

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/api/health":
            self._send({"ok": True})
        elif u.path == "/api/status":
            with DB_LOCK:
                n_read = DB.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
                n_ver = DB.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0]
            self._send({
                "service": "equipe12-fog", "uptime_s": round(time.time() - START_TS, 1),
                "mqtt": STATS["mqtt_ok"], "broker": STATS["broker"],
                "model": "model_fog.joblib" if MODEL is not None else "rules-v1",
                "readings": n_read, "verdicts": n_ver,
                "last_verdict": json.loads(STATS["last_verdict"]) if STATS["last_verdict"] else None,
            })
        elif u.path == "/api/readings":
            n = min(int(q.get("n", ["20"])[0]), 1000)
            with DB_LOCK:
                rows = DB.execute(
                    "SELECT ts,t,h,l,m,mr,e,seq FROM readings ORDER BY id DESC LIMIT ?",
                    (n,)).fetchall()
            keys = ["ts", "t", "h", "l", "m", "mr", "e", "seq"]
            self._send([dict(zip(keys, r)) for r in reversed(rows)])
        elif u.path == "/api/verdicts":
            n = min(int(q.get("n", ["20"])[0]), 1000)
            with DB_LOCK:
                rows = DB.execute(
                    "SELECT ts,seq,occ,e,t,h,l,m,mr,lat_ms FROM verdicts "
                    "ORDER BY id DESC LIMIT ?", (n,)).fetchall()
            keys = ["ts", "seq", "occ", "e", "t", "h", "l", "m", "mr", "lat_ms"]
            self._send([dict(zip(keys, r)) for r in reversed(rows)])
        else:
            self._send({"error": "unknown endpoint",
                        "routes": ["/api/health", "/api/status",
                                   "/api/readings", "/api/verdicts"]}, 404)

    def log_message(self, fmt, *args):
        pass

def serve_api(port):
    srv = ThreadingHTTPServer(("0.0.0.0", port), ApiHandler)
    print(f"[fog] REST API on http://0.0.0.0:{port}/api/status")
    srv.serve_forever()

def main():
    ap = argparse.ArgumentParser(description="EcoBuilding AI fog service")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user", default="fog12")
    ap.add_argument("--api-port", type=int, default=8000)
    ap.add_argument("--no-api", action="store_true",
                    help="disable the HTTP/REST interface")
    args = ap.parse_args()

    if not FOG_PW:
        sys.exit(
            f"No password found for fog12.\n"
            f"Put 'FOG_PW=...' in {CRED_FILE} (or export FOG_PW)."
        )

    STATS["broker"] = f"{args.broker}:{args.port}"
    if not args.no_api:
        threading.Thread(target=serve_api, args=(args.api_port,),
                         daemon=True).start()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id="equipe12-fog", protocol=mqtt.MQTTv311)
    c.username_pw_set(args.user, FOG_PW)
    c.on_connect = on_connect
    c.on_disconnect = on_disconnect
    c.on_message = on_message
    c.connect(args.broker, args.port, keepalive=30)
    print(f"[fog] service up: broker={args.broker}:{args.port} db={DB_PATH}"
          + ("" if args.no_api else f" api=http://localhost:{args.api_port}/api/status"))
    c.loop_forever()

if __name__ == "__main__":
    main()
