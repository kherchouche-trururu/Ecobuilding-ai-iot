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
    pass

def evaluate(name, y_true, y_pred):
    pass

def main():
    pass

if __name__ == "__main__":
    main()
