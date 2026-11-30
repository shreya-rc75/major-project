"""RIVA preparation: annotation formats, annotator merging, crops and slide-level grouping."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pytest
import yaml

ML = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ML))
sys.path.insert(0, str(ML / "riva"))

import prepare_data  # noqa: E402
import prepare_riva as pr  # noqa: E402

LABELS = ["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"]


def _patch(path: Path, centers):
    img = np.full((1024, 1024, 3), 230, np.uint8)
    for (x, y), lab in centers:
        cv2.circle(img, (int(x), int(y)), 40, (200, 160, 190), -1)
        cv2.circle(img, (int(x), int(y)), 8 + 3 * LABELS.index(pr.normalise_label(lab)), (80, 40, 110), -1)
    cv2.imwrite(str(path), img)


def test_label_normalisation():
    assert pr.normalise_label("ASC-H") == "ASCH"
    assert pr.normalise_label(["asc-us"]) == "ASCUS"
    assert pr.normalise_label("INFL") == "NILM" and pr.normalise_label("ENDO") == "NILM"
    assert pr.normalise_label("banana") is None


def test_label_studio_percent_format_and_majority_vote():
    task = {"data": {"image": "/data/upload/1/ab12cd34-HSIL_3_1.png"}, "annotations": [
        {"completed_by": 1, "result": [{"type": "keypoint", "value": {"x": 50, "y": 25, "keypointlabels": ["HSIL"]}}]},
        {"completed_by": 2, "result": [{"type": "keypoint", "value": {"x": 50.5, "y": 25.2, "keypointlabels": ["ASC-H"]}}]},
        {"completed_by": 3, "result": [{"type": "keypoint", "value": {"x": 49.8, "y": 24.9, "keypointlabels": ["HSIL"]}}]},
    ]}
    pts = pr.parse_points([task])
    assert len(pts) == 3 and pts[0]["image"] == "HSIL_3_1" and pts[0]["percent"]
    for p in pts:
        p["x"], p["y"] = p["x"] / 100 * 1024, p["y"] / 100 * 1024
    cells = pr.merge_cells(pts, radius=12)
    assert len(cells) == 1 and cells[0]["label"] == "HSIL" and cells[0]["agreement"] == pytest.approx(2 / 3)


def test_tie_breaks_to_more_severe():
    pts = [{"x": 10, "y": 10, "label": "LSIL"}, {"x": 11, "y": 10, "label": "HSIL"}]
    assert pr.merge_cells(pts, 12)[0]["label"] == "HSIL"


def test_plain_and_coco_formats():
    plain = {"HSIL_1_2.png": [{"x": 100, "y": 200, "label": "SCC"}, {"x": 500, "y": 500, "class": "NILM"}]}
    pts = pr.parse_points(plain)
    assert {p["image"] for p in pts} == {"HSIL_1_2"} and len(pts) == 2 and not pts[0]["percent"]
    clustered = [{"image": "LSIL_2_1.png", "x": 5, "y": 6, "labels": ["LSIL", "LSIL", "ASCUS"]}]
    assert len(pr.parse_points(clustered)) == 3
    coco = {"images": [{"id": 1, "file_name": "SCC_7_1.png"}], "categories": [{"id": 3, "name": "SCC"}],
            "annotations": [{"image_id": 1, "category_id": 3, "bbox": [90, 90, 20, 20]}]}
    p = pr.parse_points(coco)[0]
    assert (p["image"], p["x"], p["label"]) == ("SCC_7_1", 100, "SCC")


def test_crop_pads_at_borders():
    img = np.zeros((100, 100, 3), np.uint8)
    assert pr.crop(img, 2, 98, 40).shape == (40, 40, 3)


def test_end_to_end_crops_and_slide_grouping(tmp_path):
    raw = tmp_path / "riva"
    raw.mkdir()
    rng = np.random.default_rng(0)
    records = {}
    for slide_i, cat in enumerate(["HSIL", "LSIL", "ASC-US", "HSIL-LSIL", "SCC", "NILM"] * 2):
        for patch in (1, 2):
            name = f"{cat}_{slide_i}_{patch}.png"
            centers = [((150 + 140 * k, 150 + 120 * k + int(rng.integers(0, 20))), LABELS[(slide_i + k) % 6])
                       for k in range(6)]
            _patch(raw / name, centers)
            records[name] = [{"x": x, "y": y, "label": lab} for (x, y), lab in centers]
    (raw / "annotations.json").write_text(json.dumps(records))
    out = tmp_path / "cells"
    summary = pr.main(["--riva", str(raw), "--out", str(out)])
    assert sum(summary["cells"].values()) == 12 * 2 * 6 - summary["skipped_out_of_bounds"]
    sample = next(out.rglob("*.png"))
    assert cv2.imread(str(sample)).shape == (160, 160, 3)

    cfg = yaml.safe_load((ML / "configs" / "riva_stage.yaml").read_text())
    cfg["data"]["root"], cfg["data"]["splits_dir"] = str(out), str(tmp_path / "splits")
    cfg_path = tmp_path / "c.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    prepare_data.main(["--config", str(cfg_path)])
    dfs = {s: pd.read_csv(tmp_path / "splits" / f"{s}.csv") for s in ("train", "val", "test")}
    groups = {s: set(d["group"]) for s, d in dfs.items()}
    assert not groups["train"] & groups["test"] and not groups["train"] & groups["val"]
    assert all(g.split("/")[-1].count("_") == 1 for g in groups["train"])  # slide ids like "HSIL-LSIL_3"
    assert set(dfs["train"]["label"]) <= set(LABELS)


REAL = Path(__file__).resolve().parents[2] / "backend" / "tests" / "fixtures" / "riva"


def test_real_riva_csv_annotations(tmp_path):
    """Real RIVA images + raw doctor annotations (percent coordinates, up to 4 annotators, 'CA' = carcinoma)."""
    import shutil

    raw = tmp_path / "riva"
    shutil.copytree(REAL, raw)
    pts = pr.parse_csv(raw / "annotations_sample.csv")
    assert len(pts) == 76 and all(p["percent"] for p in pts)
    out = tmp_path / "cells"
    summary = pr.main(["--riva", str(raw), "--out", str(out)])
    assert summary["images_with_annotations"] == 2
    assert 30 <= sum(summary["cells"].values()) <= 60  # 76 marks by several doctors -> unique cells
    assert summary["mean_annotator_agreement"] > 0.7
    assert set(summary["cells"]) <= set(LABELS) and "NILM" in summary["cells"]


def test_released_consensus_file_uses_1024_scale(tmp_path):
    """processed.csv style: one row per cell, coordinates on a 1024-px scale."""
    f = tmp_path / "processed.csv"
    f.write_text("image_filename,annotator,nucleus_x,nucleus_y,class_annotated,class_bethesda\n"
                 "LSIL_45_3.png,Annotator 2,1000.5,526.3,ASCUS,ASCUS\nSCC_2_1.png,Annotator 1,512,256,CA,CA\n")
    pts = pr.parse_csv(f)
    assert pts[0]["x"] == pytest.approx(1000.5 / 10.24) and pr.normalise_label(pts[1]["label"]) == "SCC"
    assert pr.choose_annotation_files(tmp_path, None) == [f]
