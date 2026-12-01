#!/usr/bin/env python3
import argparse
import sqlite3
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, classification_report,
                             confusion_matrix, f1_score, precision_score,
                             recall_score)
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier, export_text

FEATURES = ["t", "h", "l", "m", "mr"]
LABEL = "occupied"
OUT_FOG = Path(__file__).resolve().parent.parent / "fog" / "model_fog.joblib"

def load_data(path: str, from_db: bool) -> pd.DataFrame:
    if from_db:
        con = sqlite3.connect(path)
        df = pd.read_sql_query(
            "SELECT ts, t, h, l, m, mr, seq, up FROM readings ORDER BY ts", con)
        con.close()
        df[LABEL] = ((df["mr"] == 1) | (df["l"] > 1200)).astype(int)
    else:
        df = pd.read_csv(path)
    return df

def evaluate(name, y_true, y_pred):
    print(f"\n== {name} ==")
    print(f"  accuracy  : {accuracy_score(y_true, y_pred):.3f}")
    print(f"  precision : {precision_score(y_true, y_pred, zero_division=0):.3f}")
    print(f"  recall    : {recall_score(y_true, y_pred, zero_division=0):.3f}")
    print(f"  f1        : {f1_score(y_true, y_pred, zero_division=0):.3f}")
    print("  confusion :")
    for row in confusion_matrix(y_true, y_pred):
        print("   ", row)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None, help="CSV path (synthetic or exported)")
    ap.add_argument("--from-db", default=None, help="SQLite db path instead of CSV")
    ap.add_argument("--test-size", type=float, default=0.25)
    ap.add_argument("--seed", type=int, default=12)
    args = ap.parse_args()

    if args.from_db:
        df = load_data(args.from_db, from_db=True)
    elif args.data:
        df = load_data(args.data, from_db=False)
    else:
        sys.exit("give --data <csv> or --from-db <sqlite>")

    print(f"[cloud] dataset: {len(df)} rows, "
          f"{df[LABEL].sum()} occupied / {(df[LABEL]==0).sum()} empty")

    X = df[FEATURES].values
    y = df[LABEL].values
    Xtr, Xte, ytr, yte = train_test_split(
        X, y, test_size=args.test_size, random_state=args.seed, stratify=y)

    tree = DecisionTreeClassifier(max_depth=5, random_state=args.seed)
    tree.fit(Xtr, ytr)
    evaluate("Reference - DecisionTree (max_depth=5)", yte, tree.predict(Xte))
    print("\n  tree rules:")
    print(export_text(tree, feature_names=FEATURES))

    forest = RandomForestClassifier(n_estimators=100, max_depth=8,
                                    random_state=args.seed, n_jobs=-1)
    forest.fit(Xtr, ytr)
    evaluate("Advanced - RandomForest (100 trees)", yte, forest.predict(Xte))

    f1_tree = f1_score(yte, tree.predict(Xte), zero_division=0)
    f1_forest = f1_score(yte, forest.predict(Xte), zero_division=0)
    best, best_name = (forest, "RandomForest") if f1_forest >= f1_tree else (tree, "DecisionTree")
    OUT_FOG.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(best, OUT_FOG)
    print(f"\n[cloud] deployed {best_name} -> {OUT_FOG}")
    print("[cloud] restart service.py and it will use it for predictions")

    tiny = DecisionTreeClassifier(max_depth=3, random_state=args.seed)
    tiny.fit(Xtr, ytr)
    evaluate("Edge candidate - tiny tree (max_depth=3, for 6.3 quantisation)",
             yte, tiny.predict(Xte))
    Path(__file__).parent.joinpath("model_edge_rules.txt").write_text(
        export_text(tiny, feature_names=FEATURES))
    print("[cloud] edge rules written to cloud/model_edge_rules.txt "
          "(transcribe these thresholds into the ESP32 sketch for S1)")

if __name__ == "__main__":
    main()
