"""Scan the raw dataset, map classes, and write leakage-safe train/val/test split CSVs.

Usage:  python ml/prepare_data.py --config ml/configs/train.yaml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import yaml
from sklearn.model_selection import StratifiedGroupKFold


def map_class(folder: str, class_map: dict) -> str | None:
    name = folder.lower()
    # Longest key first so "normal_intermediate" wins over a shorter overlapping key.
    for key in sorted(class_map, key=len, reverse=True):
        if key.lower() in name:
            return class_map[key]
    return None


def scan(cfg: dict) -> pd.DataFrame:
    dcfg = cfg["data"]
    root = Path(dcfg["root"])
    if not root.is_dir():
        raise SystemExit(f"Dataset folder not found: {root}. See ml/data/README.md for download steps.")
    exts = {e.lower() for e in dcfg["image_extensions"]}
    excludes = [p.lower() for p in dcfg.get("exclude_patterns", [])]
    group_re = re.compile(dcfg["group_regex"]) if dcfg.get("group_regex") else None

    rows, skipped = [], set()
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() not in exts or any(p in path.name.lower() for p in excludes):
            continue
        rel = path.relative_to(root)
        original = rel.parts[0] if len(rel.parts) > 1 else path.parent.name
        target = map_class(original, dcfg["class_map"])
        if target is None:
            skipped.add(original)
            continue
        m = group_re.search(path.name) if group_re else None
        # Group = source image. Without a group id each file is its own group.
        group = f"{original}/{m.group(1)}" if m else str(rel)
        rows.append({"path": str(path), "original_class": original, "label": target, "group": group})
    if skipped:
        print(f"Skipped folders with no class mapping: {sorted(skipped)}")
    if not rows:
        raise SystemExit("No images found. Check data.root and data.class_map in the config.")
    return pd.DataFrame(rows)


def split(df: pd.DataFrame, val_frac: float, test_frac: float, seed: int) -> pd.DataFrame:
    """Stratified by label, grouped by source image, so no group appears in two splits."""
    df = df.copy()
    n_test = max(2, round(1 / test_frac))
    test_idx = next(StratifiedGroupKFold(n_splits=n_test, shuffle=True, random_state=seed)
                    .split(df, df["label"], df["group"]))[1]
    df["split"] = "train"
    df.loc[df.index[test_idx], "split"] = "test"
    rest = df[df["split"] == "train"]
    n_val = max(2, round((1 - test_frac) / val_frac))
    val_idx = next(StratifiedGroupKFold(n_splits=n_val, shuffle=True, random_state=seed)
                   .split(rest, rest["label"], rest["group"]))[1]
    df.loc[rest.index[val_idx], "split"] = "val"
    return df


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="ml/configs/train.yaml")
    args = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(args.config).read_text())

    df = split(scan(cfg), cfg["data"]["val_fraction"], cfg["data"]["test_fraction"], cfg["seed"])
    for a in ("train", "val", "test"):
        for b in ("train", "val", "test"):
            if a < b:
                overlap = set(df[df.split == a].group) & set(df[df.split == b].group)
                assert not overlap, f"Group leakage between {a} and {b}: {list(overlap)[:3]}"

    out = Path(cfg["data"]["splits_dir"])
    out.mkdir(parents=True, exist_ok=True)
    for name, part in df.groupby("split"):
        part.drop(columns="split").to_csv(out / f"{name}.csv", index=False)

    summary = {
        "total_images": int(len(df)),
        "counts": {s: df[df.split == s]["label"].value_counts().to_dict() for s in ("train", "val", "test")},
        "original_classes": df["original_class"].value_counts().to_dict(),
        "file_list_sha256": hashlib.sha256("\n".join(sorted(df["path"])).encode()).hexdigest(),
        "seed": cfg["seed"],
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
