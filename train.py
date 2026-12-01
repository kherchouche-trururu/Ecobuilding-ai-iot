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
    pass

if __name__ == "__main__":
    main()
