#!/usr/bin/env python3
import argparse
import hashlib
import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE / "cloud.db"
DEFAULT_MODEL = HERE / "models" / "model_fog.joblib"
DEFAULT_EDGE = HERE / "edge_model.json"

DB_LOCK = threading.Lock()
START_TS = time.time()
STATS = {"n_rx": 0, "last": None, "first_ts": None}

def open_database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False)
    db.execute(
        """CREATE TABLE IF NOT EXISTS mesures(
               id      INTEGER PRIMARY KEY AUTOINCREMENT,
               ts      REAL,     -- cloud receive time (unix s)
               seq     INTEGER,  -- edge counter answered
               occ     INTEGER,  -- fog verdict
               payload TEXT      -- the whole verdict JSON
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_mesures_ts ON mesures(ts)")
    db.commit()
    return db

DB = None
SHA_CACHE = {"path": None, "sha": None, "size": 0, "mtime": 0}
PREDICTOR = {"est": None, "name": "-", "ver": "-", "n": 0, "sum_us": 0.0}

def load_model(path: Path):
    global_stats = PREDICTOR
    if not Path(path).is_file():
        global_stats.update(est=None, name="-", ver="-")
        return
    try:
        import joblib
        est = joblib.load(path)
        est.predict([[21.0, 50.0, 1000, 0, 0]])
        info = model_metadata(path) or {}
        global_stats.update(est=est, name=type(est).__name__,
                            ver=(info.get("sha256") or "-")[:12])
        print(f"[cloud] predictor loaded: {global_stats['name']} "
              f"v={global_stats['ver']}")
    except Exception as exc:
        global_stats.update(est=None, name="-", ver="-")
        print(f"[cloud] predictor NOT usable ({exc}) - /api/predict returns 503")

def model_metadata(path: Path):
    path = Path(path)
    if not path.is_file():
        return None
    st = path.stat()
    if (SHA_CACHE["path"] != str(path) or SHA_CACHE["mtime"] != st.st_mtime):
        SHA_CACHE.update(path=str(path), sha=hashlib.sha256(path.read_bytes()).hexdigest(),
                         size=st.st_size, mtime=st.st_mtime)
    return {"name": path.name, "sha256": SHA_CACHE["sha"], "size": SHA_CACHE["size"]}

class ApiHandler(BaseHTTPRequestHandler):
    server_version = "equipe12-cloud/1"

    def _send(self, obj, code=200, content_type="application/json; charset=utf-8"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/api/health":
                self._send({"ok": True})
            elif u.path == "/api/predict/stats":
                n = PREDICTOR["n"]
                self._send({"model": PREDICTOR["name"], "version": PREDICTOR["ver"],
                            "n": n,
                            "mean_proc_ms": round(PREDICTOR["sum_us"] / n / 1000.0, 3) if n else None})
            elif u.path == "/api/status":
                info = model_metadata(MODEL_PATH)
                with DB_LOCK:
                    n = DB.execute("SELECT COUNT(*) FROM mesures").fetchone()[0]
                edge = json.loads(EDGE_PATH.read_text()) if EDGE_PATH.is_file() else None
                self._send({
                    "service": "equipe12-cloud", "uptime_s": round(time.time() - START_TS, 1),
                    "mesures": n, "verdicts_received": STATS["n_rx"],
                    "last": STATS["last"],
                    "model": info, "edge_model_ver": (edge or {}).get("ver"),
                    "predictor": {"model": PREDICTOR["name"], "version": PREDICTOR["ver"],
                                  "n": PREDICTOR["n"]},
                    "first_ts": STATS["first_ts"],
                })
            elif u.path == "/api/mesures":
                n = min(max(int(q.get("n", ["50"])[0]), 1), 10000)
                with DB_LOCK:
                    rows = DB.execute(
                        "SELECT ts, seq, occ, payload FROM mesures ORDER BY id DESC LIMIT ?",
                        (n,)).fetchall()
                self._send([{"ts": r[0], "seq": r[1], "occ": r[2],
                             "payload": json.loads(r[3])} for r in reversed(rows)])
            elif u.path == "/api/modele/info":
                info = model_metadata(MODEL_PATH)
                if info is None:
                    self._send({"error": f"no model at {MODEL_PATH}"}, 404)
                else:
                    self._send(info)
            elif u.path == "/api/modele/latest":
                p = Path(MODEL_PATH)
                if not p.is_file():
                    self._send({"error": "no model file"}, 404)
                else:
                    self._send(p.read_bytes(), content_type="application/octet-stream")
            elif u.path == "/api/modele/edge":
                if not EDGE_PATH.is_file():
                    self._send({"error": "no edge model yet - run cloud/train.py"}, 404)
                else:
                    self._send(json.loads(EDGE_PATH.read_text()))
            else:
                self._send({"error": "unknown endpoint",
                            "routes": ["/api/health", "/api/status", "/api/mesures",
                                       "POST /api/predict", "/api/predict/stats",
                                       "/api/modele/info", "/api/modele/latest",
                                       "/api/modele/edge"]}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/predict":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                d = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError):
                self._send({"error": "invalid JSON body"}, 400)
                return
            if PREDICTOR["est"] is None:
                self._send({"error": "no predictor loaded - run cloud/train.py"}, 503)
                return
            try:
                x = [[float(d["t"]), float(d["h"]), int(d["l"]),
                      int(d.get("m", 0)), int(d.get("mr", d.get("m", 0)))]]
            except (KeyError, TypeError, ValueError) as exc:
                self._send({"error": f"bad reading: {exc}"}, 400)
                return
            t0 = time.perf_counter()
            occ = int(PREDICTOR["est"].predict(x)[0])
            dt_ms = (time.perf_counter() - t0) * 1000.0
            PREDICTOR["n"] += 1
            PREDICTOR["sum_us"] += dt_ms * 1000.0
            self._send({"occ": occ, "pred": "occupee" if occ else "vide",
                        "ver": PREDICTOR["ver"], "proc_ms": round(dt_ms, 3),
                        "ts": int(time.time())})
            return
        if u.path != "/api/mesures":
            self._send({"error": "unknown endpoint"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length) or b"[]")
        except (ValueError, json.JSONDecodeError):
            self._send({"error": "invalid JSON body"}, 400)
            return
        items = data if isinstance(data, list) else [data]
        now = time.time()
        rows = []
        for d in items:
            if not isinstance(d, dict):
                continue
            rows.append((now, d.get("seq", -1), d.get("occ", -1), json.dumps(d)))
        with DB_LOCK:
            DB.executemany("INSERT INTO mesures(ts,seq,occ,payload) VALUES (?,?,?,?)", rows)
            DB.commit()
        STATS["n_rx"] += len(rows)
        STATS["first_ts"] = STATS["first_ts"] or now
        STATS["last"] = items[-1] if items else None
        self._send({"ok": True, "stored": len(rows)})

    def log_message(self, fmt, *args):
        pass

MODEL_PATH = DEFAULT_MODEL
EDGE_PATH = DEFAULT_EDGE

def main():
    global MODEL_PATH, EDGE_PATH, DB
    ap = argparse.ArgumentParser(description="EcoBuilding AI cloud API (F.5)")
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--model", default=str(DEFAULT_MODEL),
                    help="model served by /api/modele/latest AND executed by "
                         "POST /api/predict (scenario S1 tout-Cloud)")
    ap.add_argument("--edge-model", default=str(DEFAULT_EDGE))
    args = ap.parse_args()
    MODEL_PATH = Path(args.model)
    EDGE_PATH = Path(args.edge_model)
    DB = open_database(args.db)
    load_model(MODEL_PATH)
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), ApiHandler)
    print(f"[cloud] API on http://0.0.0.0:{args.port}/api/status  "
          f"db={args.db}  model={MODEL_PATH}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[cloud] stopped")

if __name__ == "__main__":
    main()
