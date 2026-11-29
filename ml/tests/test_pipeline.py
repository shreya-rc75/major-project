"""End-to-end smoke test of the ML pipeline on tiny synthetic 'cells'.

Run from the repo root:  python -m pytest ml/tests
Synthetic data only proves the code runs; it says nothing about real accuracy.
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pytest
import torch
import yaml

ML = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ML))

import prepare_data  # noqa: E402
from cervinet import build_model, eval_transform, set_seed  # noqa: E402
from evaluate import compute_metrics, expected_calibration_error  # noqa: E402

# nucleus radius grows with grade, like the real nucleus/cytoplasm-ratio cue
FOLDERS = {"normal_intermediate": 6, "light_dysplastic": 12, "severe_dysplastic": 20}


def _make_dataset(root: Path, per_class=14):
    rng = np.random.default_rng(0)
    for folder, r in FOLDERS.items():
        (root / folder).mkdir(parents=True)
        for i in range(per_class):
            img = np.full((64, 64, 3), 235, np.uint8)
            c = tuple(int(v) for v in rng.integers(26, 38, 2))
            cv2.circle(img, c, 26, (200, 150, 190), -1)
            cv2.circle(img, c, r + int(rng.integers(-2, 3)), (90, 40, 110), -1)
            cv2.imwrite(str(root / folder / f"{i:03d}.bmp"), img)
            cv2.imwrite(str(root / folder / f"{i:03d}-d.bmp"), img)  # mask file, must be excluded


@pytest.fixture
def cfg(tmp_path):
    base = yaml.safe_load((ML / "configs" / "train.yaml").read_text())
    _make_dataset(tmp_path / "raw")
    base["data"]["root"] = str(tmp_path / "raw")
    base["data"]["splits_dir"] = str(tmp_path / "splits")
    base["model"].update(arch="mobilenet_v3_small", pretrained=False, input_size=64)
    base["train"].update(epochs=2, batch_size=8, num_workers=0, amp=False)
    base["output"] = {"models_dir": str(tmp_path / "models"), "reports_dir": str(tmp_path / "reports")}
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(base))
    return path, base


def test_class_mapping():
    cmap = {"normal_intermediate": "normal", "light_dysplastic": "low_grade", "carcinoma_in_situ": "high_grade"}
    assert prepare_data.map_class("Light_Dysplastic", cmap) == "low_grade"
    assert prepare_data.map_class("unknown", cmap) is None


def test_prepare_splits_no_leakage_and_excludes_masks(cfg):
    path, base = cfg
    prepare_data.main(["--config", str(path)])
    splits = Path(base["data"]["splits_dir"])
    dfs = {s: pd.read_csv(splits / f"{s}.csv") for s in ("train", "val", "test")}
    assert sum(len(d) for d in dfs.values()) == 42  # masks skipped
    assert not any("-d.bmp" in p for d in dfs.values() for p in d["path"])
    assert set(dfs["train"]["label"]) == {"normal", "low_grade", "high_grade"}
    assert not set(dfs["train"]["group"]) & set(dfs["test"]["group"])


def test_group_split_keeps_crops_together(tmp_path):
    rows = [{"path": f"{g}_{k}.bmp", "original_class": "x", "label": lbl, "group": f"{lbl}/{g}"}
            for lbl in ("normal", "low_grade", "high_grade") for g in range(10) for k in range(3)]
    df = prepare_data.split(pd.DataFrame(rows), 0.15, 0.15, seed=1)
    assert df.groupby("group")["split"].nunique().max() == 1


def test_metrics_shapes_and_values():
    y = np.array([0, 0, 1, 2, 2])
    probs = np.eye(3)[[0, 0, 1, 2, 1]] * 0.9 + 0.1 / 3
    m = compute_metrics(y, probs, ["normal", "low_grade", "high_grade"])
    assert m["accuracy"] == pytest.approx(0.8)
    assert m["abnormal_vs_normal"]["sensitivity"] == 1.0 and m["abnormal_vs_normal"]["false_negatives"] == 0
    assert m["per_class"]["high_grade"]["recall_sensitivity"] == 0.5
    assert 0 <= expected_calibration_error(probs, y) <= 1


def test_model_deterministic():
    set_seed(0)
    m = build_model("mobilenet_v3_small", 3).eval()
    x = torch.randn(2, 3, 64, 64)
    with torch.no_grad():
        assert torch.equal(m(x), m(x))
    assert m(x).shape == (2, 3)


def test_full_training_run(cfg):
    import baseline
    import train

    path, base = cfg
    prepare_data.main(["--config", str(path)])
    result = train.main(["--config", str(path)])
    ckpt = torch.load(result["checkpoint"], weights_only=False)
    assert ckpt["meta"]["classes"] == ["normal", "low_grade", "high_grade"] and ckpt["meta"]["temperature"] > 0
    reports = Path(base["output"]["reports_dir"])
    for f in ("metrics.json", "training_history.csv", "test_confusion_matrix.png", "test_roc.png",
              "test_reliability.png", "failure_cases/failure_cases.csv"):
        assert (reports / f).exists(), f
    meta_json = json.loads(Path(result["checkpoint"]).with_suffix(".json").read_text())
    assert len(meta_json["sha256"]) == 64
    # The checkpoint loads into a fresh model and predicts
    m = build_model(ckpt["meta"]["arch"], 3)
    m.load_state_dict(ckpt["state_dict"])
    baseline.main(["--config", str(path)])
    assert (reports / "baseline_metrics.json").exists()
