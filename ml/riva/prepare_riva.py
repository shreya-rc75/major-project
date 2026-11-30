"""Turn the RIVA dataset (1024x1024 Pap-smear patches + nucleus-point annotations) into
labelled single-cell crops for the Bethesda lesion-stage classifier.

Usage (repo root, after unzipping the Zenodo download into ml/data/raw/riva):
    python ml/riva/prepare_riva.py --riva ml/data/raw/riva --out ml/data/raw/riva_cells
    python ml/prepare_data.py --config ml/configs/riva_stage.yaml
    python ml/train.py        --config ml/configs/riva_stage.yaml

Annotation formats accepted:
  * RIVA CSV files (verified against github.com/LIA-DiTella/RIVA): columns image_filename, nucleus_x,
    nucleus_y, class_bethesda / class_annotated, annotator(_id). Raw files use % coordinates;
    the released consensus file (processed.csv, 15,949 cells) uses a 1024-px scale.
    Labels: NILM, INFL, ENDO, "Sin lesion" -> NILM; ASCUS; LSIL; ASCH; HSIL; CA -> SCC.
  * Label Studio JSON exports (tasks -> annotations -> result -> keypoint/rectangle, % coordinates)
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
    "HSIL": "HSIL", "SCC": "SCC", "CARCINOMA": "SCC", "CA": "SCC",
    "SINLESION": "NILM", "SINLESIÓN": "NILM",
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


CSV_X = ("nucleus_x", "x", "cx", "center_x")
CSV_Y = ("nucleus_y", "y", "cy", "center_y")
CSV_LABEL = ("class_bethesda", "bethesda", "label", "class", "class_annotated", "category")
CSV_IMAGE = ("image_filename", "image", "filename", "file_name", "image_name", "patch")
CSV_ANNOTATOR = ("annotator_id", "annotator", "doctor", "user")
FINAL_HINTS = ("processed", "final", "consensus", "unified_labels", "labels")


def parse_csv(path: Path) -> list[dict]:
    """RIVA-style CSV. Coordinates: <=100 -> percent; otherwise RIVA's 1024-px scale (converted to percent)."""
    import pandas as pd

    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}

    def pick(options):
        return next((cols[o] for o in options if o in cols), None)

    cx, cy, cl, ci, ca = pick(CSV_X), pick(CSV_Y), pick(CSV_LABEL), pick(CSV_IMAGE), pick(CSV_ANNOTATOR)
    if not all((cx, cy, cl, ci)):
        return []
    df = df.dropna(subset=[cx, cy, cl, ci])
    scale = 1.0 if max(df[cx].max(), df[cy].max()) <= 100.5 else 10.24  # 1024-px -> percent
    return [{"image": _stem(r[ci]), "x": float(r[cx]) / scale, "y": float(r[cy]) / scale, "label": r[cl],
             "percent": True, "annotator": (r[ca] if ca else None)} for _, r in df.iterrows()]


def choose_annotation_files(riva: Path, explicit: str | None) -> list[Path]:
    """Prefer the released consensus file over raw per-annotator files so cells are not counted twice."""
    if explicit:
        return [Path(explicit)]
    files = sorted(p for p in riva.rglob("*") if p.suffix.lower() in (".json", ".csv") and p.name != "summary.json")
    final = [p for p in files if any(h in p.stem.lower() for h in FINAL_HINTS)]
    return final[:1] if final else files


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


def load_points(f: Path, images: dict) -> list[dict]:
    if f.suffix.lower() == ".csv":
        return parse_csv(f)
    default = f.stem if f.stem in images else None  # per-image JSON named like the image
    return parse_points(json.loads(f.read_text()), default)


def inspect(riva: Path) -> None:
    files = sorted(p for p in riva.rglob("*") if p.suffix.lower() in (".json", ".csv"))
    images = [p for p in riva.rglob("*") if p.suffix.lower() in IMAGE_EXTS]
    print(f"{len(images)} images, {len(files)} JSON files under {riva}")
    print("example images:", [p.name for p in images[:5]])
    print("will use:", [str(p.relative_to(riva)) for p in choose_annotation_files(riva, None)])
    images = {p.stem: p for p in riva.rglob("*") if p.suffix.lower() in IMAGE_EXTS}
    for f in files[:4]:
        print(f"\n--- {f.relative_to(riva)}")
        print(f.read_text(errors="replace")[:800])
        pts = load_points(f, images)
        matched = sum(p["image"] in images for p in pts)
        print(f"parsed {len(pts)} points ({matched} match an image); "
              f"labels: {Counter(normalise_label(p['label']) for p in pts).most_common()}")


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--riva", default="ml/data/raw/riva")
    ap.add_argument("--out", default="ml/data/raw/riva_cells")
    ap.add_argument("--crop", type=int, default=160, help="crop size in px around each nucleus (40x)")
    ap.add_argument("--merge-radius", type=float, default=12.0,
                    help="px; points closer than this are one cell (raw multi-annotator files)")
    ap.add_argument("--annotations", help="use this annotation file instead of auto-detecting")
    ap.add_argument("--inspect", action="store_true")
    args = ap.parse_args(argv)
    riva, out = Path(args.riva), Path(args.out)
    if args.inspect:
        inspect(riva)
        return {}

    images = {p.stem: p for p in riva.rglob("*") if p.suffix.lower() in IMAGE_EXTS}
    files = choose_annotation_files(riva, args.annotations)
    consensus = len(files) == 1 and any(h in files[0].stem.lower() for h in FINAL_HINTS)
    radius = 2.0 if consensus else args.merge_radius  # released labels are already one row per cell
    print("annotation files:", [f.name for f in files], "(consensus labels)" if consensus else "")
    points: list[dict] = []
    for f in files:
        points += load_points(f, images)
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
        for i, c in enumerate(merge_cells(pts, radius)):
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
