"""Evaluation: metrics, plots, calibration and failure cases.

Usage (standalone):  python ml/evaluate.py --checkpoint ml/models/<name>.pt --split test
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import torch  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    average_precision_score,
    cohen_kappa_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    roc_auc_score,
    roc_curve,
)


def expected_calibration_error(probs: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    conf = probs.max(1)
    correct = probs.argmax(1) == y
    edges = np.linspace(0, 1, bins + 1)
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=False):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(correct[m].mean() - conf[m].mean())
    return float(ece)


def compute_metrics(y: np.ndarray, probs: np.ndarray, classes: list[str]) -> dict:
    pred = probs.argmax(1)
    labels = list(range(len(classes)))
    p, r, f, s = precision_recall_fscore_support(y, pred, labels=labels, zero_division=0)
    cm = confusion_matrix(y, pred, labels=labels)
    per_class = {}
    for i, c in enumerate(classes):
        tn = cm.sum() - cm[i].sum() - cm[:, i].sum() + cm[i, i]
        fp = cm[:, i].sum() - cm[i, i]
        y_bin = (y == i).astype(int)
        has_both = 0 < y_bin.sum() < len(y_bin)
        per_class[c] = {
            "precision": float(p[i]),
            "recall_sensitivity": float(r[i]),
            "specificity": float(tn / (tn + fp)) if tn + fp else 0.0,
            "f1": float(f[i]),
            "support": int(s[i]),
            "roc_auc": float(roc_auc_score(y_bin, probs[:, i])) if has_both else None,
            "pr_auc": float(average_precision_score(y_bin, probs[:, i])) if has_both else None,
        }
    # Screening view: any abnormality (low or high grade) vs normal.
    normal_idx = next((classes.index(n) for n in ("normal", "NILM") if n in classes), 0)
    y_abn = (y != normal_idx).astype(int)
    p_abn = 1 - probs[:, normal_idx]
    pred_abn = (pred != normal_idx).astype(int)
    tp = int(((pred_abn == 1) & (y_abn == 1)).sum())
    fn = int(((pred_abn == 0) & (y_abn == 1)).sum())
    tn = int(((pred_abn == 0) & (y_abn == 0)).sum())
    fp = int(((pred_abn == 1) & (y_abn == 0)).sum())
    binary = {
        "sensitivity": tp / (tp + fn) if tp + fn else 0.0,
        "specificity": tn / (tn + fp) if tn + fp else 0.0,
        "false_negatives": fn,
        "false_positives": fp,
        "roc_auc": float(roc_auc_score(y_abn, p_abn)) if 0 < y_abn.sum() < len(y_abn) else None,
    }
    try:
        macro_auc = float(roc_auc_score(y, probs, multi_class="ovr", average="macro", labels=labels))
    except ValueError:
        macro_auc = None
    return {
        "n": int(len(y)),
        "accuracy": float(accuracy_score(y, pred)),
        "macro_f1": float(f1_score(y, pred, average="macro", labels=labels, zero_division=0)),
        "weighted_f1": float(f1_score(y, pred, average="weighted", labels=labels, zero_division=0)),
        "macro_roc_auc": macro_auc,
        "cohen_kappa": float(cohen_kappa_score(y, pred, labels=labels)),
        "quadratic_weighted_kappa": float(cohen_kappa_score(y, pred, labels=labels, weights="quadratic")),
        "ece": expected_calibration_error(probs, y),
        "confusion_matrix": cm.tolist(),
        "per_class": per_class,
        "abnormal_vs_normal": binary,
    }


def save_plots(y: np.ndarray, probs: np.ndarray, classes: list[str], out: Path, prefix: str = "test") -> None:
    out.mkdir(parents=True, exist_ok=True)
    cm = confusion_matrix(y, probs.argmax(1), labels=range(len(classes)))
    fig, ax = plt.subplots(figsize=(5, 4.5))
    ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(len(classes)), classes, rotation=30)
    ax.set_yticks(range(len(classes)), classes)
    for i in range(len(classes)):
        for j in range(len(classes)):
            ax.text(j, i, cm[i, j], ha="center", va="center", color="white" if cm[i, j] > cm.max() / 2 else "black")
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title("Confusion matrix")
    fig.tight_layout()
    fig.savefig(out / f"{prefix}_confusion_matrix.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 4.5))
    for i, c in enumerate(classes):
        yb = (y == i).astype(int)
        if 0 < yb.sum() < len(yb):
            fpr, tpr, _ = roc_curve(yb, probs[:, i])
            ax.plot(fpr, tpr, label=f"{c} (AUC {roc_auc_score(yb, probs[:, i]):.2f})")
    ax.plot([0, 1], [0, 1], "--", color="gray")
    ax.set_xlabel("False positive rate")
    ax.set_ylabel("True positive rate")
    ax.set_title("ROC (one-vs-rest)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / f"{prefix}_roc.png", dpi=150)
    plt.close(fig)

    conf, correct = probs.max(1), probs.argmax(1) == y
    edges = np.linspace(0, 1, 11)
    accs, mids = [], []
    for lo, hi in zip(edges[:-1], edges[1:], strict=False):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            accs.append(correct[m].mean())
            mids.append(conf[m].mean())
    fig, ax = plt.subplots(figsize=(4.5, 4.5))
    ax.plot([0, 1], [0, 1], "--", color="gray", label="perfect calibration")
    ax.plot(mids, accs, "o-", label="model")
    ax.set_xlabel("Confidence")
    ax.set_ylabel("Accuracy")
    ax.set_title(f"Reliability (ECE {expected_calibration_error(probs, y):.3f})")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / f"{prefix}_reliability.png", dpi=150)
    plt.close(fig)


def save_failure_cases(paths: list[str], y: np.ndarray, probs: np.ndarray, classes: list[str], out: Path,
                       k: int = 20) -> None:
    """Copy the k most confident wrong predictions for manual review."""
    pred, conf = probs.argmax(1), probs.max(1)
    wrong = np.where(pred != y)[0]
    wrong = wrong[np.argsort(-conf[wrong])][:k]
    folder = out / "failure_cases"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    rows = []
    for rank, i in enumerate(wrong, 1):
        src = Path(paths[i])
        dst = folder / f"{rank:02d}_true-{classes[y[i]]}_pred-{classes[pred[i]]}_{conf[i]:.2f}{src.suffix}"
        shutil.copy(src, dst)
        rows.append({"rank": rank, "file": str(src), "true": classes[y[i]], "pred": classes[pred[i]],
                     "confidence": round(float(conf[i]), 4)})
    pd.DataFrame(rows).to_csv(folder / "failure_cases.csv", index=False)


@torch.no_grad()
def predict(model, loader, device, temperature: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    all_logits, all_y = [], []
    for x, y in loader:
        all_logits.append(model(x.to(device)).float().cpu())
        all_y.append(y)
    logits = torch.cat(all_logits)
    return torch.softmax(logits / temperature, 1).numpy(), torch.cat(all_y).numpy()


def main(argv=None) -> None:
    from cervinet import build_model, eval_transform
    from train import CellDataset

    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--split", default="test")
    ap.add_argument("--splits-dir", default="ml/data/splits")
    ap.add_argument("--out", default="ml/reports")
    args = ap.parse_args(argv)

    ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    meta = ckpt["meta"]
    model = build_model(meta["arch"], len(meta["classes"]))
    model.load_state_dict(ckpt["state_dict"])
    ds = CellDataset(Path(args.splits_dir) / f"{args.split}.csv", meta["classes"], eval_transform(meta["input_size"]))
    loader = torch.utils.data.DataLoader(ds, batch_size=64)
    probs, y = predict(model, loader, "cpu", meta.get("temperature", 1.0))
    metrics = compute_metrics(y, probs, meta["classes"])
    out = Path(args.out)
    save_plots(y, probs, meta["classes"], out, args.split)
    save_failure_cases(ds.paths, y, probs, meta["classes"], out)
    (out / f"{args.split}_metrics.json").write_text(json.dumps(metrics, indent=2))
    print(json.dumps({k: v for k, v in metrics.items() if k not in ("per_class", "confusion_matrix")}, indent=2))


if __name__ == "__main__":
    main()
