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
    pass

def split_by_time(df: pd.DataFrame, test_size=0.20, val_size=0.20):
    pass

def split_randomly(df: pd.DataFrame, test_size=0.20, val_size=0.20, seed=12):
    pass

def evaluate(name, y_true, y_pred):
    pass

def inference_time(model, X, n=200):
    pass

def train_edge_rules(train: pd.DataFrame, val: pd.DataFrame):
    pass

def predict_edge(em: dict, d: pd.DataFrame):
    pass

class EmWrapper:

    def __init__(self, em):
        pass

    def predict(self, X):
        pass

def main():
    pass

if __name__ == "__main__":
    main()
