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
    pass

DB = None
SHA_CACHE = {"path": None, "sha": None, "size": 0, "mtime": 0}
PREDICTOR = {"est": None, "name": "-", "ver": "-", "n": 0, "sum_us": 0.0}

def load_model(path: Path):
    pass

def model_metadata(path: Path):
    pass

class ApiHandler(BaseHTTPRequestHandler):
    server_version = "equipe12-cloud/1"

    def _send(self, obj, code=200, content_type="application/json; charset=utf-8"):
        pass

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
