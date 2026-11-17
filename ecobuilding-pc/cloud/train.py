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
    pass

if __name__ == "__main__":
    main()
