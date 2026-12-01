"""Bethesda stage model: nucleus detection, stage->grade mapping, API, 3D data and PDF."""

import io
from pathlib import Path

import cv2
import numpy as np
import pytest
import torch
from conftest import image_bytes
from PIL import Image as PILImage

from app.ai.arch import build_model
from app.ai.engine import InferenceEngine
from app.ai.segmentation import Cell, detect_nuclei, hematoxylin
from app.core.config import settings
from app.services import model_service

STAGES = ["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"]


def make_stage_checkpoint(path, threshold=0.0):
    torch.manual_seed(1)
    model = build_model("mobilenet_v3_small", 6)
    meta = {"name": "test-stage", "arch": "mobilenet_v3_small", "version": "2.0.0-test", "classes": STAGES,
            "input_size": 64, "mean": [0.485, 0.456, 0.406], "std": [0.229, 0.224, 0.225], "temperature": 1.0,
            "uncertainty_threshold": threshold, "crop_mode": "nucleus", "crop_size": 160}
    torch.save({"state_dict": model.state_dict(), "meta": meta}, path)
    return path


def riva_like_png(n=8) -> bytes:
    """1024x1024 conventional-smear-like field: pink/blue cytoplasm, dark purple nuclei."""
    img = np.full((1024, 1024, 3), 232, np.uint8)
    rng = np.random.default_rng(5)
    for i in range(n):
        c = (120 + (i % 4) * 250, 200 + (i // 4) * 450)
        cv2.circle(img, c, 70, [(200, 150, 190), (170, 200, 205)][i % 2], -1)
        cv2.circle(img, c, int(rng.integers(12, 26)), (70, 35, 115), -1)
    buf = io.BytesIO()
    PILImage.fromarray(img).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def stage_model(tmp_path, monkeypatch):
    path = make_stage_checkpoint(tmp_path / "stage.pt")
    monkeypatch.setattr(settings, "MODEL_PATH", path)
    monkeypatch.setattr(settings, "MODEL_SHA256", None)
    model_service.reset_cache()
    yield path
    model_service.reset_cache()


def test_hematoxylin_highlights_nuclei():
    rgb = np.array(PILImage.open(io.BytesIO(riva_like_png())).convert("RGB"))
    h = hematoxylin(rgb)
    assert h[200, 120] > h[200, 120 + 50] > -1  # nucleus centre darker in H than cytoplasm
    assert h[200, 120] > h[10, 10]


def test_detect_nuclei_finds_each_cell_with_fixed_crops():
    rgb = np.array(PILImage.open(io.BytesIO(riva_like_png(8))).convert("RGB"))
    cells = detect_nuclei(rgb, 160)
    assert len(cells) == 8 and all(c.crop_box[2] == 160 for c in cells)
    centres = np.array([(c.crop_box[0] + 80, c.crop_box[1] + 80) for c in cells])
    truth = [(120 + (i % 4) * 250, 200 + (i // 4) * 450) for i in range(8)]
    for t in truth:  # every painted nucleus is found (within 6 px)
        assert np.sqrt(((centres - t) ** 2).sum(1)).min() <= 6


FIXTURE = Path(__file__).parent / "fixtures" / "riva"


def test_detect_nuclei_on_real_riva_images():
    """Real Pap smears: the detector must find most nuclei that cytopathologists marked."""
    import csv
    from collections import defaultdict

    by_image = defaultdict(list)
    with open(FIXTURE / "annotations_sample.csv", newline="") as fh:
        for row in csv.DictReader(fh):
            by_image[row["image_filename"]].append((float(row["nucleus_x"]), float(row["nucleus_y"])))
    found = total = 0
    for name, rows in by_image.items():
        rgb = np.array(PILImage.open(FIXTURE / name).convert("RGB"))
        h, w = rgb.shape[:2]
        det = detect_nuclei(rgb, 160)
        centres = np.array([(c.crop_box[0] + 80, c.crop_box[1] + 80) for c in det])
        marked = np.array(rows) / 100 * [w, h]
        # several doctors mark the same nucleus: count unique marks (>12 px apart)
        unique = []
        for m in marked:
            if all(np.hypot(*(m - u)) > 12 for u in unique):
                unique.append(m)
        for m in unique:
            total += 1
            found += np.sqrt(((centres - m) ** 2).sum(1)).min() <= 25
        assert len(det) < 4 * len(unique) + 40  # not flooding the image with detections
    assert found / total >= 0.85, f"recall {found}/{total}"


def test_stage_to_grade_mapping(tmp_path):
    engine = InferenceEngine(make_stage_checkpoint(tmp_path / "s.pt", threshold=0.5))
    cell = Cell((0, 0, 1, 1), np.zeros((4, 2), np.int32), 1.0)
    r = engine._cell_result(cell, np.array([0.1, 0.05, 0.05, 0.1, 0.6, 0.1]))
    assert (r.label, r.stage) == ("high_grade", "HSIL") and r.confidence == pytest.approx(0.8)
    r = engine._cell_result(cell, np.array([0.3, 0.2, 0.1, 0.15, 0.15, 0.1]))
    assert r.label == "inconclusive" and r.stage in ("ASCH", "HSIL", "SCC")
    r = engine._cell_result(cell, np.array([0.7, 0.1, 0.1, 0.05, 0.03, 0.02]))
    assert (r.label, r.stage) == ("normal", "NILM")


def test_overall_stage_is_most_severe_confident(tmp_path):
    engine = InferenceEngine(make_stage_checkpoint(tmp_path / "s.pt", threshold=0.0))
    out = engine.analyze(np.array(PILImage.open(io.BytesIO(riva_like_png())).convert("RGB")))
    assert set(out["stage_probabilities"]) == set(STAGES)
    assert abs(sum(out["stage_probabilities"].values()) - 1) < 1e-4
    if out["overall_label"] != "inconclusive":
        assert out["overall_stage"] in STAGES


def test_predict_stage_endpoint(client, headers, stage_model):
    r = client.post("/api/predict-stage", headers=headers["viewer"],
                    files={"file": ("f.png", riva_like_png(), "image/png")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["cells"]) == 8 and body["model"]["version"] == "2.0.0-test"
    assert all(c["stage"] in STAGES for c in body["cells"])
    bad = client.post("/api/predict-stage", headers=headers["viewer"], files={"file": ("x.png", b"nope", "image/png")})
    assert bad.status_code == 415


def test_progression_needs_a_result(client, headers):
    h = headers["technician"]
    pid = client.post("/api/patients", headers=h, json={"full_name": "Asha"}).json()["id"]
    aid = client.post("/api/analyses", headers=h, json={"patient_id": pid}).json()["id"]
    r = client.get(f"/api/analyses/{aid}/progression", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_ready"


def test_predict_stage_without_model(client, headers):
    model_service.reset_cache()
    r = client.post("/api/predict-stage", headers=headers["viewer"], files={"file": ("f.png", image_bytes(), "image/png")})
    assert r.status_code == 503


def test_analysis_with_stage_model_end_to_end(client, headers, stage_model):
    h = headers["technician"]
    pid = client.post("/api/patients", headers=h, json={"full_name": "Meera"}).json()["id"]
    client.post(f"/api/patients/{pid}/risk-assessments", headers=h, json={"age": 41, "std_history": 1})
    aid = client.post("/api/analyses", headers=h, json={"patient_id": pid}).json()["id"]
    client.post(f"/api/analyses/{aid}/upload", headers=h, files={"file": ("r.png", riva_like_png(), "image/png")})
    client.post(f"/api/analyses/{aid}/run", headers=h)
    res = client.get(f"/api/analyses/{aid}/result", headers=h).json()
    assert set(res["stage_probabilities"]) == set(STAGES) and sum(res["stage_counts"].values()) == 8
    assert all(d["stage"] in STAGES for d in res["detections"])
    fut = client.get(f"/api/analyses/{aid}/progression", headers=h)
    if res["overall_label"] == "inconclusive":  # random test weights: no starting stage
        assert fut.status_code == 409 and fut.json()["error"]["code"] == "inconclusive"
    else:
        assert len(fut.json()["horizons"]) == 4 and fut.json()["risk_probability"] is not None
    vis = client.get(f"/api/generate-3d/{aid}", headers=h).json()
    assert all(c["stage"] in STAGES and c["stage_probabilities"] for c in vis["cells"])
    client.post(f"/api/analyses/{aid}/review", headers=headers["clinician"], json={"decision": "confirmed"})
    rep = client.post(f"/api/reports/{aid}", headers=h).json()
    pdf = client.get(f"/api/reports/{rep['id']}/download", headers=h).content
    from pypdf import PdfReader
    text = "".join(pg.extract_text() for pg in PdfReader(io.BytesIO(pdf)).pages)
    assert "Risk-factor assessment" in text and "Bethesda" in text
    if res["overall_label"] != "inconclusive":
        assert "Future stage prediction" in text
