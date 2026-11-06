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
        pass

    def do_POST(self):
        pass

    def log_message(self, fmt, *args):
        pass

MODEL_PATH = DEFAULT_MODEL
EDGE_PATH = DEFAULT_EDGE

def main():
    pass

if __name__ == "__main__":
    main()
