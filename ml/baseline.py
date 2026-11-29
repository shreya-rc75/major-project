"""Classical baseline for comparison: hand-crafted colour/shape/texture features +
logistic regression. Run after prepare_data.py.

Usage:  python ml/baseline.py --config ml/configs/train.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import yaml
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import compute_metrics  # noqa: E402


def features(path: str) -> np.ndarray:
    img = cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)
    img = cv2.resize(img, (128, 128))
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    # Dark region ~ nucleus: nucleus-to-image area ratio is a classic dysplasia cue.
    _, dark = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area = max((cv2.contourArea(c) for c in contours), default=0.0)
    perim = max((cv2.arcLength(c, True) for c in contours), default=1.0)
    hist = [np.histogram(hsv[..., c], bins=8, range=(0, 256))[0] / gray.size for c in range(3)]
    return np.concatenate([
        img.reshape(-1, 3).mean(0), img.reshape(-1, 3).std(0),
        *hist,
        [dark.mean() / 255, area / gray.size, 4 * np.pi * area / (perim ** 2 + 1e-6),
         cv2.Laplacian(gray, cv2.CV_64F).var() / 1000],
    ])


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="ml/configs/train.yaml")
    cfg = yaml.safe_load(Path(ap.parse_args(argv).config).read_text())
    classes, splits = cfg["classes"], Path(cfg["data"]["splits_dir"])

    def load(name):
        df = pd.read_csv(splits / f"{name}.csv")
        return np.stack([features(p) for p in df["path"]]), np.array([classes.index(c) for c in df["label"]])

    (xtr, ytr), (xte, yte) = load("train"), load("test")
    clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced"))
    clf.fit(xtr, ytr)
    probs = np.zeros((len(yte), len(classes)))
    probs[:, clf.classes_] = clf.predict_proba(xte)
    metrics = compute_metrics(yte, probs, classes)
    out = Path(cfg["output"]["reports_dir"])
    out.mkdir(parents=True, exist_ok=True)
    (out / "baseline_metrics.json").write_text(json.dumps(metrics, indent=2))
    print(json.dumps({k: metrics[k] for k in ("accuracy", "macro_f1", "macro_roc_auc", "abnormal_vs_normal")}, indent=2))
    return metrics


if __name__ == "__main__":
    main()
