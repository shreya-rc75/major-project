"""Turn the RIVA dataset (1024x1024 Pap-smear patches + nucleus-point annotations) into
labelled single-cell crops for the Bethesda lesion-stage classifier.

Usage (repo root, after unzipping the Zenodo download into ml/data/raw/riva):
    python ml/riva/prepare_riva.py --riva ml/data/raw/riva --out ml/data/raw/riva_cells
    python ml/prepare_data.py --config ml/configs/riva_stage.yaml
    python ml/train.py        --config ml/configs/riva_stage.yaml

The annotation JSON layout is not fully specified in the paper, so this parser accepts:
  * Label Studio exports (tasks -> annotations -> result -> keypoint/rectangle, % coordinates)
  * plain lists/dicts of points with x/y and a label (pixel coordinates)
  * COCO-style {"images", "annotations" (bbox or keypoints), "categories"}
Up to four annotators may label the same nucleus: points closer than --merge-radius px are
treated as one cell and its label is the majority vote (ties -> the more severe category).
Run with --inspect first to print the structure of the JSON files.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

# Bethesda lesion-stage scale, least to most severe
STAGES = ["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"]
SEVERITY = {s: i for i, s in enumerate(STAGES)}
# Non-lesion categories are grouped with NILM (negative for intraepithelial lesion)
ALIASES = {
    "NILM": "NILM", "NEGATIVE": "NILM", "NORMAL": "NILM", "INFL": "NILM", "INF": "NILM",
    "INFLAMMATORY": "NILM", "ENDO": "NILM", "ENDOCERVICAL": "NILM",
    "ASCUS": "ASCUS", "ASC-US": "ASCUS", "ASC_US": "ASCUS",
    "LSIL": "LSIL", "ASCH": "ASCH", "ASC-H": "ASCH", "ASC_H": "ASCH",
    "HSIL": "HSIL", "SCC": "SCC", "CARCINOMA": "SCC",
}
LABEL_KEYS = ("label", "labels", "class", "category", "category_name", "cell_type", "celltype", "type",
              "keypointlabels", "rectanglelabels", "choices", "bethesda")
IMAGE_KEYS = ("image", "image_name", "file_name", "filename", "file", "patch", "img", "image_id", "name")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
# HSIL_12_3.png -> slide "HSIL_12" (whole-slide diagnosis + slide number); category may contain "-"
SLIDE_RE = re.compile(r"^(?P<slide>[A-Za-z][A-Za-z\-]*_\d+)_(?P<patch>\d+)")


def normalise_label(raw) -> str | None:
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    if raw is None:
        return None
    key = re.sub(r"\s+", "", str(raw)).upper()
    return ALIASES.get(key) or ALIASES.get(key.replace("-", "").replace("_", ""))


def _find(d: dict, keys):
    lower = {k.lower(): v for k, v in d.items()}
    for k in keys:
        if k in lower and lower[k] not in (None, "", []):
            return lower[k]
    return None


def _stem(value) -> str | None:
    if value is None:
        return None
    s = str(value).split("?")[0].replace("\\", "/").split("/")[-1]
    # Label Studio prefixes uploads with "<hash>-": keep the original name
    s = re.sub(r"^[0-9a-f]{8}-", "", s)
    return Path(s).stem


def parse_points(obj, default_image: str | None = None) -> list[dict]:
    """Return [{"image": stem, "x": px or %, "y": ..., "label": raw, "percent": bool, "annotator": id}]."""
    out: list[dict] = []

    if isinstance(obj, dict) and {"images", "annotations"} <= set(obj):  # COCO
        names = {im["id"]: _stem(im.get("file_name")) for im in obj["images"]}
        cats = {c["id"]: c.get("name") for c in obj.get("categories", [])}
        for a in obj["annotations"]:
            if "bbox" in a and a["bbox"]:
                x, y, w, h = a["bbox"]
                cx, cy = x + w / 2, y + h / 2
            elif a.get("keypoints"):
                cx, cy = a["keypoints"][0], a["keypoints"][1]
            else:
                continue
            out.append({"image": names.get(a["image_id"]), "x": cx, "y": cy,
                        "label": cats.get(a.get("category_id"), a.get("category")), "percent": False,
                        "annotator": a.get("annotator") or a.get("annotator_id")})
        return out

    if isinstance(obj, list):
        for item in obj:
            out += parse_points(item, default_image)
        return out

    if not isinstance(obj, dict):
        return out

    # Label Studio task
    if "annotations" in obj or "completions" in obj:
        data = obj.get("data") or {}
        image = _stem(_find(data, IMAGE_KEYS) if isinstance(data, dict) else None) or default_image
        for ann_i, ann in enumerate(obj.get("annotations") or obj.get("completions") or []):
            annotator = ann.get("completed_by") or ann.get("annotator") or ann_i
            if isinstance(annotator, dict):
                annotator = annotator.get("id") or annotator.get("email")
            for r in ann.get("result", []):
                v = r.get("value", {})
                if "x" not in v or "y" not in v:
                    continue
                x, y = v["x"], v["y"]
                if "width" in v and "height" in v:  # rectangle -> centre
                    x, y = x + v["width"] / 2, y + v["height"] / 2
                out.append({"image": image, "x": x, "y": y, "label": _find(v, LABEL_KEYS), "percent": True,
                            "annotator": annotator})
        return out

    # Container keyed by image name: {"HSIL_1_1.png": [...points...]}
    if all(isinstance(v, list | dict) for v in obj.values()) and any(
            Path(str(k)).suffix.lower() in IMAGE_EXTS for k in obj):
        for k, v in obj.items():
            out += parse_points(v, _stem(k))
        return out

    # Single point / cell record
    x = _find(obj, ("x", "cx", "x_center", "center_x", "col"))
    y = _find(obj, ("y", "cy", "y_center", "center_y", "row"))
    image = _stem(_find(obj, IMAGE_KEYS)) or default_image
    if x is not None and y is not None:
        labels = _find(obj, LABEL_KEYS)
        annotators = _find(obj, ("annotators", "annotations_by", "votes"))
        if isinstance(labels, list) and len(labels) > 1:  # already-clustered cell with one label per annotator
            for i, lab in enumerate(labels):
                out.append({"image": image, "x": float(x), "y": float(y), "label": lab, "percent": False,
                            "annotator": (annotators[i] if isinstance(annotators, list) and i < len(annotators) else i)})
        else:
            out.append({"image": image, "x": float(x), "y": float(y), "label": labels, "percent": False,
                        "annotator": _find(obj, ("annotator", "annotator_id", "user", "doctor"))})
        return out

    # Otherwise recurse into nested containers (e.g. {"cells": [...]}, {"annotations": {...}})
    for k, v in obj.items():
        if isinstance(v, list | dict):
            out += parse_points(v, default_image if Path(str(k)).suffix.lower() not in IMAGE_EXTS else _stem(k))
    return out


def merge_cells(points: list[dict], radius: float) -> list[dict]:
    """Greedy clustering of nearby points (same nucleus, several annotators) + majority vote."""
    cells: list[dict] = []
    for p in points:
        label = normalise_label(p["label"])
        if label is None:
            continue
        for c in cells:
            if (c["x"] - p["x"]) ** 2 + (c["y"] - p["y"]) ** 2 <= radius ** 2:
                c["votes"].append(label)
                n = len(c["votes"])
                c["x"] += (p["x"] - c["x"]) / n
                c["y"] += (p["y"] - c["y"]) / n
                break
        else:
            cells.append({"x": p["x"], "y": p["y"], "votes": [label]})
    for c in cells:
        counts = Counter(c["votes"])
        top = max(counts.values())
        c["label"] = max((lab for lab, n in counts.items() if n == top), key=SEVERITY.get)
        c["agreement"] = top / len(c["votes"])
    return cells


def crop(img: np.ndarray, x: float, y: float, size: int) -> np.ndarray:
    h, w = img.shape[:2]
    half = size // 2
    pad = max(0, half - int(x), half - int(y), int(x) + half - w, int(y) + half - h)
    src = np.pad(img, ((pad, pad), (pad, pad), (0, 0)), mode="reflect") if pad else img
    x0, y0 = int(round(x)) - half + pad, int(round(y)) - half + pad
    return src[y0:y0 + size, x0:x0 + size]


def inspect(riva: Path) -> None:
    files = sorted(riva.rglob("*.json"))
    images = [p for p in riva.rglob("*") if p.suffix.lower() in IMAGE_EXTS]
    print(f"{len(images)} images, {len(files)} JSON files under {riva}")
    print("example images:", [p.name for p in images[:5]])
    for f in files[:3]:
        data = json.loads(f.read_text())
        print(f"\n--- {f.relative_to(riva)} ({type(data).__name__}, {len(data)} items)")
        sample = data[0] if isinstance(data, list) and data else data
        print(json.dumps(sample, indent=1, default=str)[:1500])
        pts = parse_points(data)
        print(f"parsed {len(pts)} points; labels: {Counter(normalise_label(p['label']) for p in pts).most_common()}")


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--riva", default="ml/data/raw/riva")
    ap.add_argument("--out", default="ml/data/raw/riva_cells")
    ap.add_argument("--crop", type=int, default=160, help="crop size in px around each nucleus (40x)")
    ap.add_argument("--merge-radius", type=float, default=12.0)
    ap.add_argument("--inspect", action="store_true")
    args = ap.parse_args(argv)
    riva, out = Path(args.riva), Path(args.out)
    if args.inspect:
        inspect(riva)
        return {}

    images = {p.stem: p for p in riva.rglob("*") if p.suffix.lower() in IMAGE_EXTS}
    points: list[dict] = []
    for f in sorted(riva.rglob("*.json")):
        default = f.stem if f.stem in images else None  # per-image JSON named like the image
        points += parse_points(json.loads(f.read_text()), default)
    by_image = defaultdict(list)
    for p in points:
        if p["image"] in images:
            by_image[p["image"]].append(p)
    if not by_image:
        raise SystemExit("No annotations matched any image. Run with --inspect and check the JSON structure.")

    counts, agreements, skipped = Counter(), [], 0
    for stem, pts in sorted(by_image.items()):
        with Image.open(images[stem]) as im:
            rgb = np.array(im.convert("RGB"))
        h, w = rgb.shape[:2]
        for p in pts:
            if p["percent"]:
                p["x"], p["y"] = p["x"] / 100 * w, p["y"] / 100 * h
        m = SLIDE_RE.match(stem)
        slide = m.group("slide") if m else stem
        for i, c in enumerate(merge_cells(pts, args.merge_radius)):
            if not (0 <= c["x"] < w and 0 <= c["y"] < h):
                skipped += 1
                continue
            folder = out / c["label"]
            folder.mkdir(parents=True, exist_ok=True)
            Image.fromarray(crop(rgb, c["x"], c["y"], args.crop)).save(folder / f"{slide}_{stem.split('_')[-1]}_{i:03d}.png")
            counts[c["label"]] += 1
            agreements.append(c["agreement"])
    summary = {"images_with_annotations": len(by_image), "cells": dict(counts),
               "mean_annotator_agreement": round(float(np.mean(agreements)), 3), "skipped_out_of_bounds": skipped}
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    main()
