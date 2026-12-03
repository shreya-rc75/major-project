"""Train the cell classifier, calibrate it, evaluate on the held-out test set, and save
a versioned checkpoint with metadata.

Usage:
    python ml/prepare_data.py --config ml/configs/train.yaml
    python ml/train.py        --config ml/configs/train.yaml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import yaml
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, Dataset

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cervinet import IMAGENET_MEAN, IMAGENET_STD, build_model, eval_transform, set_seed, train_transform  # noqa: E402
from evaluate import compute_metrics, predict, save_failure_cases, save_plots  # noqa: E402


class CellDataset(Dataset):
    def __init__(self, csv_path: Path, classes: list[str], transform):
        df = pd.read_csv(csv_path)
        self.paths = df["path"].tolist()
        self.labels = [classes.index(lbl) for lbl in df["label"]]
        self.transform = transform

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        with Image.open(self.paths[i]) as img:
            x = self.transform(img.convert("RGB"))
        return x, self.labels[i]


def fit_temperature(logits: torch.Tensor, y: torch.Tensor) -> float:
    """Temperature scaling (Guo et al., 2017): one scalar fitted on validation logits."""
    log_t = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.1, max_iter=100)
    nll = nn.CrossEntropyLoss()

    def closure():
        opt.zero_grad()
        loss = nll(logits / log_t.exp(), y)
        loss.backward()
        return loss

    opt.step(closure)
    return float(log_t.exp().clamp(0.05, 20).item())


@torch.no_grad()
def collect_logits(model, loader, device):
    model.eval()
    outs, ys = [], []
    for x, y in loader:
        outs.append(model(x.to(device)).float().cpu())
        ys.append(y)
    return torch.cat(outs), torch.cat(ys)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="ml/configs/train.yaml")
    ap.add_argument("--epochs", type=int, help="override config (quick tests)")
    args = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(args.config).read_text())
    if args.epochs:
        cfg["train"]["epochs"] = args.epochs

    set_seed(cfg["seed"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    classes = cfg["classes"]
    splits = Path(cfg["data"]["splits_dir"])
    size = cfg["model"]["input_size"]
    tcfg = cfg["train"]
    print(f"Device: {device}")

    train_ds = CellDataset(splits / "train.csv", classes, train_transform(size, cfg["augment"]))
    val_ds = CellDataset(splits / "val.csv", classes, eval_transform(size))
    test_ds = CellDataset(splits / "test.csv", classes, eval_transform(size))
    g = torch.Generator().manual_seed(cfg["seed"])
    loader_kw = dict(batch_size=tcfg["batch_size"], num_workers=tcfg["num_workers"], pin_memory=device.type == "cuda")
    train_dl = DataLoader(train_ds, shuffle=True, generator=g, **loader_kw)
    val_dl = DataLoader(val_ds, **loader_kw)
    test_dl = DataLoader(test_ds, **loader_kw)

    model = build_model(cfg["model"]["arch"], len(classes), cfg["model"]["pretrained"]).to(device)

    counts = np.bincount(train_ds.labels, minlength=len(classes)).astype(float)
    weights = torch.tensor(counts.sum() / (len(classes) * np.maximum(counts, 1)), dtype=torch.float32)
    criterion = nn.CrossEntropyLoss(weight=weights.to(device) if tcfg["class_weighted_loss"] else None,
                                    label_smoothing=tcfg["label_smoothing"])
    opt = torch.optim.AdamW(model.parameters(), lr=tcfg["lr"], weight_decay=tcfg["weight_decay"])
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=tcfg["epochs"])
    use_amp = tcfg["amp"] and device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    out_models = Path(cfg["output"]["models_dir"])
    out_reports = Path(cfg["output"]["reports_dir"])
    out_models.mkdir(parents=True, exist_ok=True)
    out_reports.mkdir(parents=True, exist_ok=True)
    best_path = out_models / "_best_weights.pt"

    history, best_f1, patience = [], -1.0, 0
    for epoch in range(1, tcfg["epochs"] + 1):
        t0 = time.time()
        model.train()
        total, n = 0.0, 0
        for x, y in train_dl:
            x, y = x.to(device), y.to(device)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=use_amp):
                loss = criterion(model(x), y)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            total += loss.item() * len(y)
            n += len(y)
        sched.step()
        val_probs, val_y = predict(model, val_dl, device)
        val_m = compute_metrics(val_y, val_probs, classes)
        row = {"epoch": epoch, "train_loss": total / n, "val_accuracy": val_m["accuracy"],
               "val_macro_f1": val_m["macro_f1"], "val_abnormal_sensitivity": val_m["abnormal_vs_normal"]["sensitivity"],
               "seconds": round(time.time() - t0, 1)}
        history.append(row)
        print(json.dumps(row))
        if val_m["macro_f1"] > best_f1:
            best_f1, patience = val_m["macro_f1"], 0
            torch.save(model.state_dict(), best_path)
        else:
            patience += 1
            if patience >= tcfg["early_stopping_patience"]:
                print(f"Early stopping at epoch {epoch}")
                break

    model.load_state_dict(torch.load(best_path, map_location=device))
    best_path.unlink()

    # Calibrate on validation, evaluate once on test.
    val_logits, val_y = collect_logits(model, val_dl, device)
    temperature = fit_temperature(val_logits, val_y)
    test_probs, test_y = predict(model, test_dl, device, temperature)
    test_uncal, _ = predict(model, test_dl, device, 1.0)
    metrics = compute_metrics(test_y, test_probs, classes)
    metrics["ece_before_calibration"] = compute_metrics(test_y, test_uncal, classes)["ece"]
    metrics["temperature"] = temperature

    name = f"{cfg['model']['arch']}-v{cfg['model_version']}"
    ckpt_path = out_models / f"{name}.pt"
    meta = {
        "name": name,
        "arch": cfg["model"]["arch"],
        "version": cfg["model_version"],
        "classes": classes,
        "input_size": size,
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "temperature": temperature,
        "uncertainty_threshold": cfg["inference"]["uncertainty_threshold"],
        # How the backend should find cells: whole-cell segmentation or fixed crops around nuclei
        "crop_mode": cfg["inference"].get("crop_mode", "cell"),
        "crop_size": cfg["inference"].get("crop_size"),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "dataset": json.loads((splits / "summary.json").read_text()) if (splits / "summary.json").exists() else None,
        "test_metrics": {k: metrics[k] for k in ("accuracy", "macro_f1", "macro_roc_auc", "cohen_kappa",
                                                 "abnormal_vs_normal")},
        "config": cfg,
    }
    torch.save({"state_dict": model.cpu().state_dict(), "meta": meta}, ckpt_path)
    digest = sha256_file(ckpt_path)
    (out_models / f"{name}.json").write_text(json.dumps({**meta, "sha256": digest}, indent=2, default=str))

    (out_reports / "metrics.json").write_text(json.dumps(metrics, indent=2))
    pd.DataFrame(history).to_csv(out_reports / "training_history.csv", index=False)
    save_plots(test_y, test_probs, classes, out_reports, "test")
    save_failure_cases(test_ds.paths, test_y, test_probs, classes, out_reports)

    print("\n=== Test set (calibrated) ===")
    print(json.dumps({k: metrics[k] for k in ("accuracy", "macro_f1", "macro_roc_auc", "cohen_kappa", "ece",
                                             "ece_before_calibration", "abnormal_vs_normal")}, indent=2))
    print(f"\nSaved {ckpt_path}\nSHA-256 {digest}")
    print(f"Use it in the backend: set MODEL_PATH=../{ckpt_path.as_posix()} and MODEL_SHA256={digest} in backend/.env")
    return {"checkpoint": str(ckpt_path), "sha256": digest, "metrics": metrics}


if __name__ == "__main__":
    main()
