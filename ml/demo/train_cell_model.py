"""Train the bundled CerviNexa cell-stage model on CPU (no pretrained weights needed).

Data (both real, expert-labelled Pap-smear cells):
  * SIPaKMeD (Plissiti et al., ICIP 2018) single-cell crops, 5 cell types, with its own
    Training / Validation / Test folders.
  * RIVA nucleus-centred crops made by ml/riva/prepare_riva.py (optional).

Label mapping onto the Bethesda scale used by the app:
  Superficial-Intermediate, Parabasal, Metaplastic -> NILM   (benign / normal)
  Koilocytotic                                      -> LSIL   (HPV cytopathic effect)
  Dyskeratotic                                      -> HSIL   (abnormal keratinisation; high-grade end)
  RIVA NILM -> NILM, RIVA LSIL -> LSIL, RIVA ASCH/HSIL/SCC -> HSIL (high grade)

The model therefore predicts three of the six Bethesda stages (NILM, LSIL, HSIL). The
full six-stage model is trained on the complete RIVA set with ml/colab_riva_stage.ipynb.

Usage:
  python ml/demo/train_cell_model.py --sipakmed path/to/sipakmed --riva-cells path/to/riva_cells \
      --out ml/models/model.pt --epochs 18
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn
from torchvision import models
from torchvision.transforms import v2

CLASSES = ["NILM", "LSIL", "HSIL"]
SIPAKMED_MAP = {
    "Superficial-Intermediate": "NILM", "Parabasal": "NILM", "Metaplastic": "NILM",
    "Koilocytotic": "LSIL", "Dyskeratotic": "HSIL",
}
RIVA_MAP = {"NILM": "NILM", "LSIL": "LSIL", "ASCH": "HSIL", "HSIL": "HSIL", "SCC": "HSIL"}
CROP = 160          # crop size the app cuts around each detected nucleus
INPUT = 128         # network input size
SIPAKMED_SCALE = 0.6  # SIPaKMeD pixels are smaller than RIVA's 40x pixels; brings cells to app scale
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
RAW: dict[str, list] = {}
GLASS = np.array([236, 234, 240], np.float32)


def on_glass(rgb: np.ndarray, size: int = CROP) -> np.ndarray:
    """Cell at app scale on clear-glass background with a feathered edge (like a sparse smear)."""
    h, w = rgb.shape[:2]
    s = min(SIPAKMED_SCALE, size * 0.97 / max(h, w))
    im = cv2.resize(rgb, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA).astype(np.float32)
    h, w = im.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    d = ((xx - (w - 1) / 2) / (w / 2)) ** 2 + ((yy - (h - 1) / 2) / (h / 2)) ** 2
    a = np.clip((1.15 - d) / 0.45, 0, 1)[..., None]
    t = np.tile(GLASS, (size, size, 1))
    y0, x0 = (size - h) // 2, (size - w) // 2
    t[y0:y0 + h, x0:x0 + w] = a * im + (1 - a) * t[y0:y0 + h, x0:x0 + w]
    return t.astype(np.uint8)


def build_field(cells, rng: random.Random, cols=8, rows=6):
    """Arrange labelled cells into one image, as a user upload would contain several cells."""
    glass = rng.random() < 0.6
    field = np.zeros((rows * CROP, cols * CROP, 3), np.uint8)
    labels = np.zeros((rows, cols), int)
    for i, (rgb, label) in enumerate(cells[:cols * rows]):
        r, c = divmod(i, cols)
        tile = on_glass(rgb) if glass else to_app_crop(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        field[r * CROP:(r + 1) * CROP, c * CROP:(c + 1) * CROP] = tile
        labels[r, c] = label
    return field, labels


def app_windows(field, labels, rng: random.Random, max_windows=60):
    """The exact windows the app classifies: detected nuclei, labelled by the cell they fall in."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.ai.segmentation import detect_nuclei

    out = []
    h, w = field.shape[:2]
    cells = detect_nuclei(field, CROP)
    rng.shuffle(cells)
    for cell in cells[:max_windows]:
        x0, y0, side = cell.crop_box
        cx, cy = x0 + side // 2, y0 + side // 2
        r, c = min(cy // CROP, labels.shape[0] - 1), min(cx // CROP, labels.shape[1] - 1)
        pad = max(0, -x0, -y0, x0 + side - w, y0 + side - h)
        src = cv2.copyMakeBorder(field, pad, pad, pad, pad, cv2.BORDER_REPLICATE) if pad else field
        crop = src[y0 + pad:y0 + pad + side, x0 + pad:x0 + pad + side]
        out.append((cv2.resize(crop, (CROP, CROP), interpolation=cv2.INTER_AREA), int(labels[r, c])))
    return out


def field_items(raw, rng: random.Random, passes=1):
    items = []
    for _ in range(passes):
        cells = raw[:]
        rng.shuffle(cells)
        for i in range(0, len(cells) - 47, 48):
            field, labels = build_field(cells[i:i + 48], rng)
            items += app_windows(field, labels, rng)
    return items


def field_report(model, raw, temperature, rng: random.Random) -> dict:
    """Whole-image check on held-out cells: all-normal images vs mostly-abnormal images."""
    normal = [x for x in raw if x[1] == 0]
    abnormal = [x for x in raw if x[1] > 0]
    res = {}
    for name, pool, n_ab in [("normal_images", normal, 0), ("abnormal_images_83pct", None, 40)]:
        shares = []
        for _ in range(6):
            if pool is not None:
                cells = rng.sample(pool, 48)
            else:
                cells = rng.sample(abnormal, n_ab) + rng.sample(normal, 48 - n_ab)
                rng.shuffle(cells)
            field, labels = build_field(cells, rng)
            win = app_windows(field, labels, rng, max_windows=300)
            lg, _ = logits_of(model, win)
            pred = torch.softmax(lg / temperature, 1).argmax(1)
            shares.append(float((pred > 0).float().mean()))
        res[name] = {"mean_share_called_abnormal": round(float(np.mean(shares)), 3),
                     "per_image": [round(x, 3) for x in shares]}
    return res


def to_app_crop(bgr: np.ndarray) -> np.ndarray:
    """Place a tight single-cell crop on a CROP x CROP canvas at the app's pixel scale."""
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    s = SIPAKMED_SCALE
    if max(h, w) * s > CROP:  # very large cells: shrink to fit
        s = CROP / max(h, w)
    rgb = cv2.resize(rgb, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    h, w = rgb.shape[:2]
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    canvas = np.empty((CROP, CROP, 3), np.uint8)
    canvas[:] = np.median(border, axis=0).astype(np.uint8)  # slide background colour
    y0, x0 = (CROP - h) // 2, (CROP - w) // 2
    canvas[y0:y0 + h, x0:x0 + w] = rgb
    return canvas


def load_sipakmed(root: Path) -> dict[str, list[tuple[np.ndarray, int]]]:
    splits = {}
    for split, folder in [("train", "Training"), ("val", "Validation"), ("test", "Test")]:
        items = []
        for d in sorted((root / folder).iterdir()):
            cell_type = d.name.removeprefix("im_")
            if cell_type not in SIPAKMED_MAP:
                continue
            label = CLASSES.index(SIPAKMED_MAP[cell_type])
            for p in sorted(d.glob("*.bmp")):
                img = cv2.imread(str(p))
                if img is not None:
                    items.append((to_app_crop(img), label))
                    RAW.setdefault(split, []).append((cv2.cvtColor(img, cv2.COLOR_BGR2RGB), label))
        splits[split] = items
    return splits


def load_riva(root: Path, rng: random.Random) -> tuple[list, list]:
    items = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        if d.name not in RIVA_MAP:
            continue
        label = CLASSES.index(RIVA_MAP[d.name])
        for p in sorted(d.glob("*.png")):
            img = cv2.imread(str(p))
            if img is not None:
                items.append((cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), (CROP, CROP)), label))
    rng.shuffle(items)
    n_val = max(1, len(items) // 7)
    return items[n_val:], items[:n_val]


class Cells(torch.utils.data.Dataset):
    def __init__(self, items, train: bool):
        self.items = items
        self.train = train
        self.aug = v2.Compose([
            v2.RandomHorizontalFlip(), v2.RandomVerticalFlip(),
            v2.RandomResizedCrop(INPUT, scale=(0.55, 1.0), ratio=(0.85, 1.18), antialias=True),
            v2.ColorJitter(0.3, 0.3, 0.35, 0.06),
            v2.RandomApply([v2.GaussianBlur(5, (0.1, 1.5))], p=0.25),
        ])

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        img, label = self.items[i]
        if self.train:
            # cells have no orientation: rotate with reflected borders (no black corners)
            rot = cv2.getRotationMatrix2D((CROP / 2, CROP / 2), random.uniform(0, 360), 1.0)
            img = cv2.warpAffine(img, rot, (CROP, CROP), borderMode=cv2.BORDER_REFLECT_101)
            x = self.aug(torch.from_numpy(img).permute(2, 0, 1))
        else:  # exactly what the app does: resize the CROP window to INPUT
            x = torch.from_numpy(cv2.resize(img, (INPUT, INPUT), interpolation=cv2.INTER_AREA)).permute(2, 0, 1)
        x = x.float() / 255.0
        x = (x - torch.tensor(MEAN)[:, None, None]) / torch.tensor(STD)[:, None, None]
        return x, label


def build(num_classes: int) -> nn.Module:
    m = models.resnet18(weights=None)
    m.fc = nn.Linear(m.fc.in_features, num_classes)
    return m


@torch.no_grad()
def logits_of(model, items) -> tuple[torch.Tensor, torch.Tensor]:
    model.eval()
    dl = torch.utils.data.DataLoader(Cells(items, False), batch_size=128)
    out, ys = [], []
    for x, y in dl:
        out.append(model(x))
        ys.append(y)
    return torch.cat(out), torch.cat(ys)


def fit_temperature(logits: torch.Tensor, y: torch.Tensor) -> float:
    t = torch.ones(1, requires_grad=True)
    opt = torch.optim.LBFGS([t], lr=0.05, max_iter=200)

    def closure():
        opt.zero_grad()
        loss = nn.functional.cross_entropy(logits / t.clamp_min(0.05), y)
        loss.backward()
        return loss

    opt.step(closure)
    return float(t.clamp_min(0.05))


def metrics(logits: torch.Tensor, y: torch.Tensor, temperature: float) -> dict:
    p = torch.softmax(logits / temperature, 1)
    pred = p.argmax(1)
    k = len(CLASSES)
    cm = np.zeros((k, k), int)
    for t_, p_ in zip(y.tolist(), pred.tolist(), strict=True):
        cm[t_, p_] += 1
    per = {}
    for i, c in enumerate(CLASSES):
        tp, fn, fp = cm[i, i], cm[i].sum() - cm[i, i], cm[:, i].sum() - cm[i, i]
        rec = tp / max(tp + fn, 1)
        prec = tp / max(tp + fp, 1)
        per[c] = {"sensitivity": round(float(rec), 3), "precision": round(float(prec), 3),
                  "f1": round(float(2 * prec * rec / max(prec + rec, 1e-9)), 3), "n": int(cm[i].sum())}
    # abnormal (LSIL or HSIL) vs NILM: the screening question
    ab_true, ab_pred = y > 0, pred > 0
    sens = float((ab_true & ab_pred).sum() / max(ab_true.sum(), 1))
    spec = float((~ab_true & ~ab_pred).sum() / max((~ab_true).sum(), 1))
    conf = p.max(1).values
    bins = torch.linspace(0, 1, 11)
    ece = 0.0
    for lo, hi in zip(bins[:-1], bins[1:], strict=True):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += float(m.float().mean() * abs((pred[m] == y[m]).float().mean() - conf[m].mean()))
    return {
        "accuracy": round(float((pred == y).float().mean()), 3),
        "macro_f1": round(float(np.mean([v["f1"] for v in per.values()])), 3),
        "abnormal_sensitivity": round(sens, 3), "abnormal_specificity": round(spec, 3),
        "ece": round(ece, 3), "per_class": per, "confusion_matrix": cm.tolist(), "labels": CLASSES,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sipakmed", type=Path, required=True)
    ap.add_argument("--riva-cells", type=Path)
    ap.add_argument("--out", type=Path, default=Path("ml/models/model.pt"))
    ap.add_argument("--report", type=Path, default=Path("ml/reports/cell_model_metrics.json"))
    ap.add_argument("--epochs", type=int, default=18)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--init", type=Path, help="start from an existing checkpoint (fine-tune)")
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--no-field-windows", action="store_true",
                    help="train on centred crops only (not the off-centre windows the app also sees)")
    args = ap.parse_args()

    torch.manual_seed(42)
    rng = random.Random(42)
    torch.set_num_threads(args.threads)

    data = load_sipakmed(args.sipakmed)
    if args.riva_cells and args.riva_cells.exists():
        r_train, r_val = load_riva(args.riva_cells, rng)
        data["train"] += r_train
        data["val"] += r_val
    if not args.no_field_windows:
        data["train"] += field_items(RAW["train"], rng)
        data["val"] += field_items(RAW["val"], rng)
    for k, v in data.items():
        print(k, len(v), np.bincount([y for _, y in v], minlength=len(CLASSES)).tolist(), flush=True)

    counts = np.bincount([y for _, y in data["train"]], minlength=len(CLASSES))
    weights = torch.tensor(counts.sum() / (len(CLASSES) * counts), dtype=torch.float32)
    model = build(len(CLASSES))
    if args.init:
        ck = torch.load(args.init, map_location="cpu", weights_only=False)
        model.load_state_dict({k: v.float() if v.is_floating_point() else v for k, v in ck["state_dict"].items()})
    dl = torch.utils.data.DataLoader(Cells(data["train"], True), batch_size=64, shuffle=True,
                                     num_workers=1, persistent_workers=True, drop_last=True)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=5e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=args.epochs * len(dl), pct_start=0.15)
    crit = nn.CrossEntropyLoss(weight=weights, label_smoothing=0.05)

    best, best_state = -1.0, None
    for epoch in range(args.epochs):
        model.train()
        t0, tot = time.time(), 0.0
        for x, y in dl:
            opt.zero_grad()
            loss = crit(model(x), y)
            loss.backward()
            opt.step()
            sched.step()
            tot += float(loss) * len(y)
        vl, vy = logits_of(model, data["val"])
        m = metrics(vl, vy, 1.0)
        print(f"epoch {epoch + 1}/{args.epochs} loss {tot / len(dl.dataset):.3f} "
              f"val acc {m['accuracy']} macroF1 {m['macro_f1']} ({time.time() - t0:.0f}s)", flush=True)
        if m["macro_f1"] > best:
            best = m["macro_f1"]
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    model.load_state_dict(best_state)
    vl, vy = logits_of(model, data["val"])
    temperature = fit_temperature(vl, vy)
    tl, ty = logits_of(model, data["test"])
    report = {
        "model": "resnet18 (trained from scratch, CPU)",
        "classes": CLASSES,
        "temperature": round(temperature, 3),
        "train_cells": len(data["train"]), "val_cells": len(data["val"]), "test_cells": len(data["test"]),
        "validation": metrics(vl, vy, temperature),
        "test_sipakmed": metrics(tl, ty, temperature),
        "whole_image_check": field_report(model, RAW["test"], temperature, random.Random(7)),
        "label_mapping": {"sipakmed": SIPAKMED_MAP, "riva": RIVA_MAP},
    }
    print(json.dumps({k: report[k] for k in ("test_sipakmed", "whole_image_check")}, indent=2))

    meta = {
        "name": "cervinexa-cell-stage", "version": "1.1.0", "arch": "resnet18",
        "classes": CLASSES, "input_size": INPUT, "mean": MEAN, "std": STD,
        "temperature": temperature, "uncertainty_threshold": 0.5,
        "crop_mode": "nucleus", "crop_size": CROP,
        "training_data": "SIPaKMeD single cells + RIVA nucleus crops (real, expert-labelled)",
        "whole_image_check": report["whole_image_check"],
        "test_metrics": {k: report["test_sipakmed"][k] for k in
                         ("accuracy", "macro_f1", "abnormal_sensitivity", "abnormal_specificity", "ece")},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # half precision halves the file; the app loads it into a float32 model
    torch.save({"meta": meta, "state_dict": {k: (v.half() if v.is_floating_point() else v)
                                             for k, v in model.state_dict().items()}}, args.out)
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    report["sha256"] = digest
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2))
    print("saved", args.out, f"{args.out.stat().st_size / 1e6:.1f} MB", "sha256", digest)


if __name__ == "__main__":
    main()
