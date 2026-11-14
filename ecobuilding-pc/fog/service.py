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
    STATS["edge_status"] = d
    STATS["edge_status_ts"] = time.time()
    print(f"[edge-status] {json.dumps(d)}")

def read_edge_model(path):
    path = Path(path)
    if not path.is_file():
        return None
    try:
        em = json.loads(path.read_text())
        keys = ("l_hi", "mr_w", "m_w", "l_w", "bias")
        out = {k: int(em[k]) for k in keys}
        out["ver"] = str(em.get("ver", "unknown"))
        return out
    except Exception as exc:
        print(f"[fog] edge model file unreadable ({exc}) - edge keeps its defaults")
        return None

def send_edge_model(client, edge_model):
    if edge_model is None:
        return False
    client.publish(TOPIC_MODEL, json.dumps(edge_model), qos=1, retain=True)
    print(f"[fog] edge model published (retained) on {TOPIC_MODEL}: {edge_model}")
    return True

FATAL = threading.Event()

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print(f"[fog] connected, subscribing {ROOT}#")
        client.subscribe(ROOT + "#", qos=1)
        STATS["mqtt_ok"] = True
        send_edge_model(client, EDGE_MODEL)
    else:
        print(f"[fog] connect failed, reason_code={reason_code}"
              + ("  (5 = not authorised: check FOG_PW in broker.env)" if reason_code == 5 else ""))
        if reason_code in (4, 5):
            FATAL.set()
            client.disconnect()

def on_disconnect(client, userdata, flags, reason_code, properties):
    if STATS["mqtt_ok"]:
        print(f"[fog] broker connection lost (rc={reason_code}) - reconnecting...")
    STATS["mqtt_ok"] = False

def on_message(client, userdata, msg):
    try:
        d = json.loads(msg.payload)
    except (json.JSONDecodeError, UnicodeDecodeError):
        STATS["n_bad"] += 1
        print(f"[fog] bad json on {msg.topic}: {msg.payload[:60]!r}")
        return
    if msg.topic == TOPIC_SENSORS:
        process_reading(d, client, CLOUD)
    elif msg.topic == TOPIC_STATUS:
        update_node_status(d, client)

class CloudLink:

    def __init__(self, base_url, poll_s, model_path, edge_model_path, on_new_edge_model):
        self.base = base_url.rstrip("/")
        self.poll_s = poll_s
        self.model_path = Path(model_path)
        self.edge_model_path = Path(edge_model_path)
        self.on_new_edge_model = on_new_edge_model
        self.stats = {"url": self.base, "enabled": True, "ok": False, "sent": 0,
                      "pending": 0, "failed": 0, "dropped": 0, "last_error": None,
                      "model_checks": 0, "model_updates": 0}
        self._next_try = 0.0
        self._next_poll = time.time() + 3.0
        self._fails = 0
        self.stop = threading.Event()

    def _http(self, method, path, data=None, timeout=5):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()

    def _sender(self):
        while not self.stop.wait(1.0):
            try:
                self._cap_outbox()
                if time.time() < self._next_try:
                    continue
                with DB_LOCK:
                    rows = DB.execute("SELECT id, payload FROM outbox ORDER BY id LIMIT 100").fetchall()
                if not rows:
                    continue
                status, _ = self._http("POST", "/api/mesures",
                                       [json.loads(p) for _, p in rows], timeout=5)
                if status != 200:
                    raise ValueError(f"cloud answered {status}")
                with DB_LOCK:
                    DB.executemany("DELETE FROM outbox WHERE id=?", [(i,) for i, _ in rows])
                    DB.commit()
                self.stats["ok"], self.stats["last_error"] = True, None
                self.stats["sent"] += len(rows)
                self._fails = 0
                self._next_try = 0.0
            except (urllib.error.URLError, OSError, ValueError) as exc:
                self._fails += 1
                self.stats["ok"] = False
                self.stats["last_error"] = f"{type(exc).__name__}: {exc}"[:160]
                self.stats["failed"] += 1
                self._next_try = time.time() + min(30.0, 2.0 ** self._fails)
                if self._fails <= 3 or self._fails % 20 == 0:
                    print(f"[fog] cloud unreachable, retry in "
                          f"{min(30.0, 2.0 ** self._fails):.0f}s "
                          f"({self.stats['last_error']})")
            except Exception as exc:
                import traceback
                self.stats["last_error"] = f"sender bug: {type(exc).__name__}: {exc}"[:160]
                print("[fog] sender thread caught an unexpected error "
                      "(buffered rows are kept):")
                traceback.print_exc()
            self.stats["pending"] = self.pending()

    def _cap_outbox(self):
        with DB_LOCK:
            n = DB.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
            if n > MAX_OUTBOX:
                old = DB.execute("SELECT id FROM outbox ORDER BY id LIMIT ?", (n - MAX_OUTBOX,)).fetchall()
                DB.executemany("DELETE FROM outbox WHERE id=?", old)
                DB.commit()
                self.stats["dropped"] += len(old)

    def pending(self):
        with DB_LOCK:
            return DB.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def _poller(self):
        while not self.stop.wait(5.0):
            if time.time() < self._next_poll:
                continue
            self._next_poll = time.time() + self.poll_s
            try:
                _, raw = self._http("GET", "/api/modele/info")
                info = json.loads(raw)
                self.stats["model_checks"] += 1
                if info.get("sha256") and info["sha256"][:12] != MODEL.version:
                    _, blob = self._http("GET", "/api/modele/latest")
                    if hashlib.sha256(blob).hexdigest() != info["sha256"]:
                        raise ValueError("sha256 mismatch on downloaded model")
                    tmp = self.model_path.with_suffix(".part")
                    tmp.write_bytes(blob)
                    os.replace(tmp, self.model_path)
                    if MODEL.reload():
                        self.stats["model_updates"] += 1
                        print(f"[fog] cloud delivered model {MODEL.name} v={MODEL.version} "
                              f"({len(blob)} bytes) - reloaded")
                _, raw = self._http("GET", "/api/modele/edge")
                em = json.loads(raw)
                if em.get("ver") and (EDGE_MODEL is None or em["ver"] != EDGE_MODEL.get("ver")):
                    self.edge_model_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.edge_model_path.with_suffix(".part")
                    tmp.write_text(json.dumps(em, indent=1))
                    os.replace(tmp, self.edge_model_path)
                    self.on_new_edge_model(em)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                self.stats["last_error"] = f"{type(exc).__name__}: {exc}"[:160]

    def predict_remote(self, d):
        try:
            _, raw = self._http("POST", "/api/predict",
                                {"t": d["t"], "h": d["h"], "l": d["l"],
                                 "m": d["m"], "mr": d["mr"]}, timeout=8)
            out = json.loads(raw)
            self.stats["remote_ok"] = self.stats.get("remote_ok", 0) + 1
            return int(out["occ"]), f"cloud:{out.get('ver', '?')}"
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            self.stats["fallbacks"] = self.stats.get("fallbacks", 0) + 1
            self.stats["last_error"] = f"predict: {type(exc).__name__}: {exc}"[:160]
            occ, ver = MODEL.predict(d)
            return occ, f"local-fallback({ver})"

    def start(self):
        threading.Thread(target=self._sender, name="cloud-sender", daemon=True).start()
        if not MODEL.rules_only:
            threading.Thread(target=self._poller, name="cloud-poller", daemon=True).start()

def apply_edge_model(em):
    global EDGE_MODEL
    try:
        EDGE_MODEL = {k: int(em[k]) for k in ("l_hi", "mr_w", "m_w", "l_w", "bias")}
        EDGE_MODEL["ver"] = str(em.get("ver", "unknown"))
    except (KeyError, TypeError, ValueError) as exc:
        print(f"[fog] edge model from the cloud is invalid ({exc}) - ignored")
        return
    send_edge_model(MQTT_CLIENT, EDGE_MODEL)
    print(f"[fog] edge model {EDGE_MODEL['ver']} received from the cloud -> edge")

class ApiHandler(BaseHTTPRequestHandler):
    server_version = "equipe12-fog/2"

    def _send(self, obj, code=200, content_type="application/json; charset=utf-8"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _n(self, q, default=20):
        try:
            return max(1, min(int(q.get("n", [default])[0]), 100000))
        except ValueError:
            return default

    def _probe_clause(self, q, prefix="", default="0"):
        p = q.get("probe", [default])[0]
        return {"0": f"{prefix}probe=0", "1": f"{prefix}probe=1"}.get(p, "1=1")

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/api/health":
                self._send({"ok": True})
            elif u.path == "/api/status":
                self._send(status_snapshot())
            elif u.path == "/api/readings":
                n = self._n(q)
                with DB_LOCK:
                    rows = DB.execute(
                        f"SELECT ts,t,h,l,m,mr,e,seq,up,probe FROM readings "
                        f"WHERE {self._probe_clause(q)} ORDER BY id DESC LIMIT ?", (n,)).fetchall()
                keys = ["ts", "t", "h", "l", "m", "mr", "e", "seq", "up", "probe"]
                self._send([dict(zip(keys, r)) for r in reversed(rows)])
            elif u.path == "/api/verdicts":
                n = self._n(q)
                with DB_LOCK:
                    rows = DB.execute(
                        f"SELECT ts,seq,occ,e,t,h,l,m,mr,lat_ms,probe,ver FROM verdicts "
                        f"WHERE {self._probe_clause(q)} ORDER BY id DESC LIMIT ?", (n,)).fetchall()
                keys = ["ts", "seq", "occ", "e", "t", "h", "l", "m", "mr", "lat_ms", "probe", "ver"]
                self._send([dict(zip(keys, r)) for r in reversed(rows)])
            elif u.path == "/api/export.csv":
                self._send(export_csv(self._probe_clause(q, prefix="r.")),
                           content_type="text/csv; charset=utf-8")
            elif u.path == "/api/edge/model":
                self._send(EDGE_MODEL or {"error": "no edge model yet - run cloud/train.py"}, 200 if EDGE_MODEL else 404)
            else:
                self._send({"error": "unknown endpoint",
                            "routes": ["/api/health", "/api/status", "/api/readings",
                                       "/api/verdicts", "/api/export.csv", "/api/edge/model",
                                       "POST /api/reload"]}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/reload":
            has_model = MODEL.reload()
            send_edge_model(MQTT_CLIENT, EDGE_MODEL)
            self._send({"reloaded": True, "model": MODEL.name, "version": MODEL.version,
                        "error": MODEL.error,
                        "edge_model_published": EDGE_MODEL is not None})
        else:
            self._send({"error": "unknown endpoint"}, 404)

    def log_message(self, fmt, *args):
        pass

def quality():
    with DB_LOCK:
        row = DB.execute(
            "SELECT COUNT(*), SUM(e = occ) FROM verdicts WHERE probe = 0 AND e IN (0,1) "
            "AND id > (SELECT MAX(id) - ? FROM verdicts)", (QUALITY_WINDOW,)).fetchone()
    n = row[0] or 0
    agree = (row[1] or 0) / n if n else None
    return {"n": n, "agree_edge_fog": None if agree is None else round(agree, 4),
            "retrain_recommended": (agree is not None and n >= 200 and agree < RETRAIN_BELOW),
            "rule": f"retrain when agreement < {RETRAIN_BELOW:.0%} on the last {QUALITY_WINDOW} verdicts"}

def status_snapshot():
    with DB_LOCK:
        n_read = DB.execute("SELECT COUNT(*) FROM readings WHERE probe=0").fetchone()[0]
        n_ver = DB.execute("SELECT COUNT(*) FROM verdicts WHERE probe=0").fetchone()[0]
        pending = DB.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    since = time.time() - STATS["edge_last_ts"] if STATS["edge_last_ts"] else None
    cloud = dict(CLOUD.stats) if CLOUD is not None else {
        "url": None, "enabled": False, "ok": None, "sent": 0, "pending": pending, "failed": 0,
        "dropped": 0, "last_error": None, "model_checks": 0, "model_updates": 0}
    cloud["pending"] = pending
    return {
        "service": "equipe12-fog", "uptime_s": round(time.time() - START_TS, 1),
        "mqtt": STATS["mqtt_ok"], "broker": STATS["broker"],
        "infer_mode": INFER_MODE,
        "model": MODEL.name, "model_version": MODEL.version, "model_size": MODEL.size,
        "model_error": MODEL.error, "model_file": str(MODEL.path),
        "edge_model": EDGE_MODEL,
        "readings": n_read, "verdicts": n_ver,
        "probes": STATS["n_probe"], "bad_messages": STATS["n_bad"],
        "last_verdict": STATS["last_verdict"],
        "edge": {"online": since is not None and since < EDGE_OFFLINE_S,
                 "seconds_since_reading": None if since is None else round(since, 1),
                 "last_seq": STATS["edge_last_seq"],
                 "status": STATS.get("edge_status")},
        "quality": quality(),
        "cloud": cloud,
    }

def export_csv(where):
    import io
    buf = io.StringIO()
    buf.write("ts,t,h,l,m,mr,e,seq,up,occ,lat_ms,ver\n")
    with DB_LOCK:
        rows = DB.execute(
            f"SELECT r.ts, r.t, r.h, r.l, r.m, r.mr, r.e, r.seq, r.up, v.occ, v.lat_ms, v.ver "
            f"FROM readings r LEFT JOIN verdicts v "
            f"  ON v.seq = r.seq AND v.ts >= r.ts - 0.5 AND v.ts <= r.ts + 5 "
            f"WHERE {where} ORDER BY r.id"
        ).fetchall()
    for r in rows:
        buf.write(",".join("" if v is None else str(v) for v in r) + "\n")
    return buf.getvalue().encode()

def serve_api(port):
    srv = ThreadingHTTPServer(("0.0.0.0", port), ApiHandler)
    print(f"[fog] REST API on http://0.0.0.0:{port}/api/status")
    srv.serve_forever()

def connect_broker(client, host, port):
    delay = 1.0
    while True:
        try:
            client.connect(host, port, keepalive=30)
            return
        except OSError as exc:
            print(f"[fog] broker {host}:{port} unreachable ({exc}) - retry in {delay:.0f}s "
                  "(is the broker started?)")
            time.sleep(delay)
            delay = min(delay * 2, 15.0)

def main():
    global DB, MODEL, EDGE_MODEL, CLOUD, MQTT_CLIENT, INFER_MODE
    ap = argparse.ArgumentParser(description="EcoBuilding AI fog service")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user", default="fog12")
    ap.add_argument("--client-id", default="equipe12-fog")
    ap.add_argument("--api-port", type=int, default=8000)
    ap.add_argument("--no-api", action="store_true",
                    help="disable the HTTP/REST interface")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="SQLite file (default fog/data/sensors.db)")
    ap.add_argument("--model", default=str(DEFAULT_MODEL), help="fog model file (default fog/model_fog.joblib)")
    ap.add_argument("--rules-only", action="store_true",
                    help="ignore model_fog.joblib and use the v1 rule")
    ap.add_argument("--infer-mode", default="local", choices=["local", "cloud"],
                    help="local = decide in the fog (scenario S2, default); "
                         "cloud = relay every decision to the Cloud API "
                         "(scenario S1, needs --cloud-url)")
    ap.add_argument("--edge-model", default=str(DEFAULT_EDGE_MODEL),
                    help="edge parameters published on edge/commande/modele (default cloud/edge_model.json)")
    ap.add_argument("--no-edge-model", action="store_true",
                    help="do not publish the retained edge model")
    ap.add_argument("--cloud-url", default=None,
                    help="Cloud API base URL, e.g. http://127.0.0.1:8001 (enables REST forwarding + model pull)")
    ap.add_argument("--cloud-poll", type=float, default=30.0,
                    help="seconds between two model version checks (default 30)")
    ap.add_argument("--creds", default=None,
                    help="credentials file (default ~/.ecobuilding-ai/broker.env)")
    args = ap.parse_args()

    pw = read_password("FOG_PW", args.creds)
    if not pw:
        sys.exit(
            f"No password found for {args.user}.\n"
            f"Put 'FOG_PW=...' in {args.creds or DEFAULT_CRED_FILE} (or export FOG_PW)."
        )

    DB = open_database(args.db)
    INFER_MODE = args.infer_mode
    if INFER_MODE == "cloud" and not args.cloud_url:
        sys.exit("--infer-mode cloud requires --cloud-url (the Cloud API base URL)")
    MODEL = FogModel(args.model, rules_only=args.rules_only)
    if MODEL.estimator is not None:
        print(f"[fog] model_fog.joblib loaded: {MODEL.name} v={MODEL.version} ({MODEL.size} bytes)")
    elif MODEL.error:
        print(f"[fog] model_fog.joblib NOT usable ({MODEL.error}) - using the rule-based predictor")
    else:
        print("[fog] no model_fog.joblib yet - using the rule-based predictor")
    EDGE_MODEL = None if args.no_edge_model else read_edge_model(args.edge_model)
    CLOUD = None
    if args.cloud_url:
        CLOUD = CloudLink(args.cloud_url, args.cloud_poll, args.model, args.edge_model,
                          apply_edge_model)
        CLOUD.stats["pending"] = CLOUD.pending()

    STATS["broker"] = f"{args.broker}:{args.port}"
    if not args.no_api:
        threading.Thread(target=serve_api, args=(args.api_port,), daemon=True).start()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id=args.client_id, protocol=mqtt.MQTTv311)
    c.username_pw_set(args.user, pw)
    c.reconnect_delay_set(min_delay=1, max_delay=15)
    c.on_connect = on_connect
    c.on_disconnect = on_disconnect
    c.on_message = on_message
    MQTT_CLIENT = c

    print(f"[fog] service up: broker={args.broker}:{args.port} db={DB.execute('PRAGMA database_list').fetchone()[2]}"
          + ("" if args.no_api else f" api=http://localhost:{args.api_port}/api/status")
          + (f" cloud={args.cloud_url}" if args.cloud_url else "")
          + f" infer={INFER_MODE}")
    connect_broker(c, args.broker, args.port)
    if CLOUD is not None:
        CLOUD.start()
    try:
        c.loop_forever(retry_first_connection=False)
    except KeyboardInterrupt:
        pass
    finally:
        if CLOUD is not None:
            CLOUD.stop.set()
        try:
            c.disconnect()
        except Exception:
            pass
        print("\n[fog] stopped")
    if FATAL.is_set():
        sys.exit(1)

if __name__ == "__main__":
    main()
