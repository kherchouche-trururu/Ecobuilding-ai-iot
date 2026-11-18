#!/usr/bin/env python3
import argparse
import csv
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, classification_report,
                             confusion_matrix, f1_score, precision_score,
                             recall_score)
from sklearn.tree import DecisionTreeClassifier, export_text

FEATURES = ["t", "h", "l", "m", "mr"]
LABEL = "occupied"

HERE = Path(__file__).resolve().parent
FOG_DIR = HERE.parent / "fog"
OUT_FOG = FOG_DIR / "model_fog.joblib"
OUT_ARCHIVE = HERE / "models"
EDGE_RULES = HERE / "model_edge_rules.txt"
EDGE_JSON = HERE / "edge_model.json"

def load_data(path: str, from_db: bool) -> pd.DataFrame:
    if from_db:
        con = sqlite3.connect(path)
        df = pd.read_sql_query(
            "SELECT ts, t, h, l, m, mr, seq, up, probe FROM readings "
            "WHERE probe = 0 ORDER BY ts", con)
        con.close()
        df[LABEL] = ((df["mr"] == 1) | (df["l"] > 1200)).astype(int)
    else:
        df = pd.read_csv(path)
    return df

def split_by_time(df: pd.DataFrame, test_size=0.20, val_size=0.20):
    row_count = len(df)
    test_count = max(1, int(row_count * test_size))
    validation_count = max(1, int(row_count * val_size))
    train_rows = df.iloc[: row_count - validation_count - test_count]
    validation_rows = df.iloc[row_count - validation_count - test_count: row_count - test_count]
    test_rows = df.iloc[row_count - test_count:]
    return train_rows, validation_rows, test_rows

def split_randomly(df: pd.DataFrame, test_size=0.20, val_size=0.20, seed=12):
    from sklearn.model_selection import train_test_split
    rest, test = train_test_split(df, test_size=test_size, random_state=seed, stratify=df[LABEL])
    train, val = train_test_split(rest, test_size=val_size / (1 - test_size),
                                  random_state=seed, stratify=rest[LABEL])
    return train, val, test

def evaluate(name, y_true, y_pred):
    acc = accuracy_score(y_true, y_pred)
    pre = precision_score(y_true, y_pred, zero_division=0)
    rec = recall_score(y_true, y_pred, zero_division=0)
    f1 = f1_score(y_true, y_pred, zero_division=0)
    print(f"\n== {name} ==")
    print(f"  accuracy  : {acc:.3f}")
    print(f"  precision : {pre:.3f}")
    print(f"  recall    : {rec:.3f}")
    print(f"  f1        : {f1:.3f}")
    print("  confusion :")
    for row in confusion_matrix(y_true, y_pred):
        print("   ", row)
    return {"model": name, "accuracy": round(acc, 4), "precision": round(pre, 4),
            "recall": round(rec, 4), "f1": round(f1, 4)}

def inference_time(model, X, n=200):
    X = np.asarray(X, dtype=float)[:n]
    t0 = time.perf_counter()
    for x in X:
        model.predict(x.reshape(1, -1))
    return (time.perf_counter() - t0) / len(X) * 1e6

def train_edge_rules(train: pd.DataFrame, val: pd.DataFrame):
    candidate_thresholds = {1200}
    threshold_tree = DecisionTreeClassifier(max_depth=3, random_state=12)
    threshold_tree.fit(train[FEATURES].values, train[LABEL].values)
    fitted_tree = threshold_tree.tree_
    for i in range(fitted_tree.node_count):
        f = fitted_tree.feature[i]
        if f == 2:
            candidate_thresholds.add(int(round(fitted_tree.threshold[i])))

    best_rules = None
    for light_limit in sorted(candidate_thresholds):
        def as_bit(d: pd.DataFrame):
            return np.column_stack([
                (d["l"].values > light_limit).astype(float),
                d["m"].values.astype(float),
                d["mr"].values.astype(float),
            ])
        Xtr, ytr = as_bit(train), train[LABEL].values
        Xva, yva = as_bit(val), val[LABEL].values
        if Xtr[:, 0].std() == 0:
            continue
        linear_model = LogisticRegression(C=1.0, max_iter=500)
        linear_model.fit(Xtr, ytr)
        weights = linear_model.coef_[0].copy()
        bias = linear_model.intercept_[0]
        for scale in (1, 2, 4, 8):
            scaled_weights = np.rint(weights * scale).astype(int)
            scaled_bias = int(round(-bias * scale))
            if not scaled_weights.any():
                continue
            predicted = (scaled_bias - scaled_weights[0] * Xva[:, 0] - scaled_weights[1] * Xva[:, 1] - scaled_weights[2] * Xva[:, 2]) <= 0
            f1 = f1_score(yva, predicted.astype(int), zero_division=0)
            if best_rules is None or f1 > best_rules["f1_val"]:
                best_rules = {"l_hi": light_limit, "mr_w": int(scaled_weights[2]), "m_w": int(scaled_weights[1]),
                        "l_w": int(scaled_weights[0]), "bias": scaled_bias, "f1_val": round(float(f1), 4)}
    return best_rules, threshold_tree

def predict_edge(em: dict, d: pd.DataFrame):
    score = (em["bias"]
             - em["l_w"] * (d["l"].values > em["l_hi"]).astype(int)
             - em["m_w"] * d["m"].values.astype(int)
             - em["mr_w"] * d["mr"].values.astype(int))
    return (score <= 0).astype(int)

class EmWrapper:

    def __init__(self, em):
        self.em = em

    def predict(self, X):
        l, m, mr = X[:, 2], X[:, 3], X[:, 4]
        score = (self.em["bias"]
                 - self.em["l_w"] * (l > self.em["l_hi"]).astype(int)
                 - self.em["m_w"] * np.asarray(m, dtype=int)
                 - self.em["mr_w"] * np.asarray(mr, dtype=int))
        return (score <= 0).astype(int)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None, help="CSV path (synthetic or exported)")
    ap.add_argument("--from-db", default=None, help="SQLite db path instead of CSV")
    ap.add_argument("--test-size", type=float, default=0.20)
    ap.add_argument("--val-size", type=float, default=0.20)
    ap.add_argument("--split", default="chrono", choices=["chrono", "random"],
                    help="chrono = no-leakage time-ordered split (default); "
                         "random = conventional but leaky, for comparison")
    ap.add_argument("--seed", type=int, default=12)
    ap.add_argument("--no-deploy", action="store_true",
                    help="do not write fog/model_fog.joblib")
    args = ap.parse_args()

    if args.from_db:
        df = load_data(args.from_db, from_db=True)
        src = f"db:{args.from_db}"
    elif args.data:
        df = load_data(args.data, from_db=False)
        src = f"csv:{args.data}"
    else:
        sys.exit("give --data <csv> or --from-db <sqlite>")

    for col in FEATURES:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    bad = df[FEATURES].isna().any(axis=1)
    if bad.any():
        print(f"[cloud] dropped {int(bad.sum())} rows with non-numeric features")
        df = df[~bad]
    if not set(df.columns) >= {LABEL}:
        sys.exit(f"dataset has no '{LABEL}' column (use --from-db, or generate_data.py)")

    if args.split == "chrono":
        train, val, test = split_by_time(df, args.test_size, args.val_size)
        split_desc = (f"chronological (no leakage): train {len(train)} / "
                      f"val {len(val)} / test {len(test)} rows, time-ordered")
    else:
        train, val, test = split_randomly(df, args.test_size, args.val_size, args.seed)
        split_desc = f"RANDOM split (LEAKY for this generator): {len(train)}/{len(val)}/{len(test)}"

    print(f"[cloud] dataset: {len(df)} rows from {src}")
    print(f"[cloud] labels : {int(df[LABEL].sum())} occupied / {int((df[LABEL]==0).sum())} empty")
    print(f"[cloud] split  : {split_desc}")
    Xtr, ytr = train[FEATURES].values, train[LABEL].values
    Xva, yva = val[FEATURES].values, val[LABEL].values
    Xte, yte = test[FEATURES].values, test[LABEL].values

    results = []

    OUT_ARCHIVE.mkdir(exist_ok=True)
    tree = DecisionTreeClassifier(max_depth=5, random_state=args.seed)
    tree.fit(Xtr, ytr)
    _ = evaluate("Reference - DecisionTree d=5 [validation]", yva, tree.predict(Xva))
    results.append(evaluate("Reference - DecisionTree d=5 [TEST]", yte, tree.predict(Xte)))
    tpath = OUT_ARCHIVE / "model_tree_d5.joblib"
    joblib.dump(tree, tpath, compress=3)
    results[-1]["size_bytes"] = tpath.stat().st_size
    results[-1]["infer_us"] = round(inference_time(tree, Xte), 1)
    results[-1]["layer"] = "S2-fog-reference (tree d=5)"

    forest = RandomForestClassifier(n_estimators=100, max_depth=8,
                                    random_state=args.seed, n_jobs=-1)
    forest.fit(Xtr, ytr)
    _ = evaluate("Advanced - RandomForest 100x8 [validation]", yva, forest.predict(Xva))
    results.append(evaluate("Advanced - RandomForest 100x8 [TEST]", yte, forest.predict(Xte)))
    fpath = OUT_ARCHIVE / "model_forest.joblib"
    joblib.dump(forest, fpath, compress=3)
    results[-1]["size_bytes"] = fpath.stat().st_size
    results[-1]["infer_us"] = round(inference_time(forest, Xte), 1)
    results[-1]["layer"] = "S1-cloud-advanced (forest 100x8)"

    em, tiny = train_edge_rules(train, val)
    if em is None:
        print("[cloud] could not fit an EM model (no usable light threshold)")
    else:
        OUT_ARCHIVE.mkdir(exist_ok=True)
        EDGE_JSON.write_text(json.dumps(
            {"l_hi": em["l_hi"], "mr_w": em["mr_w"], "m_w": em["m_w"],
             "l_w": em["l_w"], "bias": em["bias"],
             "ver": "em-" + hashlib.sha1(json.dumps(em, sort_keys=True)
                                         .encode()).hexdigest()[:8],
             "trained": time.strftime("%Y-%m-%d %H:%M:%S"), "f1_val": em["f1_val"]},
            indent=1))
        edge_rules = export_text(tiny, feature_names=FEATURES)
        EDGE_RULES.write_text(edge_rules)
        _ = evaluate("Edge candidate - tiny tree d=3 [validation]", yva, tiny.predict(Xva))
        results.append(evaluate("Edge EM (5 integers) [TEST]", yte,
                                predict_edge(em, test)))
        results[-1]["size_bytes"] = EDGE_JSON.stat().st_size
        results[-1]["infer_us"] = round(inference_time(EmWrapper(em), Xte), 1)
        results[-1]["layer"] = "S3-edge (EM, 5 integers)"
        print("\n  EM parameters (sketch.ino EM struct / edge_model.json):")
        print(f"    {{ l_hi: {em['l_hi']}, mr_w: {em['mr_w']}, m_w: {em['m_w']}, "
              f"l_w: {em['l_w']}, bias: {em['bias']} }}")
        print("  tiny-tree rules (for the report, model_edge_rules.txt):")
        print("  " + edge_rules.replace("\n", "\n  "))

    fog_candidates = results[:2]
    best = max(fog_candidates, key=lambda r: r["f1"])
    best_model = forest if "RandomForest" in best["model"] else tree
    if not args.no_deploy:
        joblib.dump(best_model, OUT_FOG, compress=3)
        OUT_ARCHIVE.mkdir(exist_ok=True)
        joblib.dump(best_model, OUT_ARCHIVE / "model_fog.joblib", compress=3)
        print(f"\n[cloud] deployed {best['model'].split(' [')[0]} "
              f"(selected on validation F1={best['f1']}) -> {OUT_FOG}")
        print("[cloud] restart service.py (or POST /api/reload) to use it")
    else:
        print("\n[cloud] --no-deploy: fog model NOT written")

    results_path = OUT_ARCHIVE / "results.csv"
    with results_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["model", "layer", "accuracy", "precision",
                                          "recall", "f1", "size_bytes", "infer_us"])
        w.writeheader()
        for r in results:
            w.writerow(r)
    print(f"[cloud] metrics table -> {results_path}")
    print("\n[cloud] compression summary (for section 5 of the report):")
    for r in results:
        kb = r.get("size_bytes", 0) / 1024.0
        print(f"    {r['model'][:38]:38s} size {kb:8.1f} Ko   infer ~{r.get('infer_us','-')} us [I]")
    if em is not None and len(results) >= 3:
        loss = best["f1"] - results[-1]["f1"]
        print(f"    compression loss forest -> EM: {loss:+.4f} F1 (measured, "
              f"{results[-1]['size_bytes']} B vs {results[1]['size_bytes']/1024:.0f} Ko)")
    print("\n[cloud] NOTE: on noiseless synthetic data expect ~1.000 everywhere - "
          "it is a pipeline sanity check, not a result. Retrain on real data "
          "(--from-db) or noise-injected synthetic data for the report numbers.")

if __name__ == "__main__":
    main()
