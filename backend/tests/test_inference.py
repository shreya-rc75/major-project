"""Inference pipeline tests with a tiny randomly-initialised model.

The predictions are meaningless (random weights); these tests check the plumbing:
segmentation, calibration/uncertainty, Grad-CAM, artefacts, storage and API contract.
"""

import io

import cv2
import numpy as np
import pytest
import torch
from conftest import image_bytes
from PIL import Image as PILImage

from app.ai.arch import build_model
from app.ai.engine import CellResult, InferenceEngine
from app.ai.segmentation import Cell, segment_cells
from app.core.config import settings
from app.services import model_service

CLASSES = ["normal", "low_grade", "high_grade"]


def make_checkpoint(path, threshold=0.0, temperature=1.0):
    torch.manual_seed(0)
    model = build_model("mobilenet_v3_small", 3)
    meta = {"name": "test-mobilenet", "arch": "mobilenet_v3_small", "version": "0.0.1", "classes": CLASSES,
            "input_size": 64, "mean": [0.485, 0.456, 0.406], "std": [0.229, 0.224, 0.225],
            "temperature": temperature, "uncertainty_threshold": threshold}
    torch.save({"state_dict": model.state_dict(), "meta": meta}, path)
    return path


def slide_png(size=900, n=6) -> bytes:
    """Light background with several dark 'cells' - a multi-cell field of view."""
    img = np.full((size, size, 3), 235, np.uint8)
    rng = np.random.default_rng(1)
    for i in range(n):
        c = (120 + (i % 3) * 300, 180 + (i // 3) * 450)
        cv2.circle(img, c, 70, (190, 140, 180), -1)
        cv2.circle(img, c, int(rng.integers(18, 35)), (80, 40, 100), -1)
    buf = io.BytesIO()
    PILImage.fromarray(img).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def model_file(tmp_path, monkeypatch):
    path = make_checkpoint(tmp_path / "model.pt")
    monkeypatch.setattr(settings, "MODEL_PATH", path)
    monkeypatch.setattr(settings, "MODEL_SHA256", None)
    model_service.reset_cache()
    yield path
    model_service.reset_cache()


def _new_analysis(client, h, data):
    pid = client.post("/api/patients", headers=h, json={"full_name": "Asha"}).json()["id"]
    aid = client.post("/api/analyses", headers=h, json={"patient_id": pid}).json()["id"]
    assert client.post(f"/api/analyses/{aid}/upload", headers=h,
                       files={"file": ("x.png", data, "image/png")}).status_code == 201
    return aid


def test_segmentation_single_vs_multi():
    single = np.array(PILImage.open(io.BytesIO(image_bytes(size=(200, 160)))).convert("RGB"))
    assert len(segment_cells(single)) == 1
    multi = np.array(PILImage.open(io.BytesIO(slide_png())).convert("RGB"))
    cells = segment_cells(multi)
    assert 4 <= len(cells) <= 8
    for c in cells:
        x, y, w, h = c.bbox
        assert 0 <= x and 0 <= y and x + w <= 900 and y + h <= 900


def test_engine_outputs(tmp_path):
    engine = InferenceEngine(make_checkpoint(tmp_path / "m.pt"))
    rgb = np.array(PILImage.open(io.BytesIO(slide_png())).convert("RGB"))
    out = engine.analyze(rgb)
    assert out["heatmap"].shape == rgb.shape[:2] and 0 <= out["heatmap"].min() and out["heatmap"].max() <= 1
    assert abs(sum(out["class_probabilities"].values()) - 1) < 1e-4
    assert out["overall_label"] in CLASSES + ["inconclusive"]
    # deterministic
    assert engine.analyze(rgb)["class_probabilities"] == out["class_probabilities"]


def test_high_threshold_makes_everything_inconclusive(tmp_path):
    engine = InferenceEngine(make_checkpoint(tmp_path / "m.pt", threshold=0.99))
    rgb = np.array(PILImage.open(io.BytesIO(image_bytes(size=(200, 200)))).convert("RGB"))
    out = engine.analyze(rgb)
    assert out["overall_label"] == "inconclusive"
    assert all(c.label == "inconclusive" for c in out["cells"])


def _cr(label, conf):
    return CellResult(Cell((0, 0, 1, 1), np.zeros((4, 2), np.int32), 1.0), label, conf, {})


def test_aggregation_is_severity_first(tmp_path):
    engine = InferenceEngine(make_checkpoint(tmp_path / "m.pt"))
    agg = engine._aggregate
    assert agg([_cr("normal", .9), _cr("low_grade", .7), _cr("high_grade", .65)]) == ("high_grade", .65)
    assert agg([_cr("normal", .9), _cr("low_grade", .7)])[0] == "low_grade"
    assert agg([_cr("normal", .9), _cr("normal", .8)]) == ("normal", pytest.approx(.85))
    assert agg([_cr("normal", .9), _cr("inconclusive", .5)])[0] == "inconclusive"


def test_aggregation_of_many_cells_ignores_isolated_false_positives(tmp_path):
    agg = InferenceEngine(make_checkpoint(tmp_path / "m.pt"))._aggregate
    normal_smear = [_cr("normal", .9)] * 46 + [_cr("high_grade", .95), _cr("low_grade", .85), _cr("low_grade", .6)]
    assert agg(normal_smear)[0] == "normal"  # 2 confident abnormal cells of 49 (4%)
    lesion = [_cr("normal", .9)] * 40 + [_cr("high_grade", .9)] * 4 + [_cr("low_grade", .85)] * 4
    assert agg(lesion)[0] == "high_grade"    # 8 of 48 (17%), 4 high grade
    low = [_cr("normal", .9)] * 40 + [_cr("low_grade", .85)] * 8
    assert agg(low)[0] == "low_grade"
    unsure = [_cr("inconclusive", .45)] * 30 + [_cr("normal", .9)] * 10
    assert agg(unsure)[0] == "inconclusive"


def test_full_api_run(client, headers, model_file):
    h = headers["technician"]
    aid = _new_analysis(client, h, slide_png())
    r = client.post(f"/api/analyses/{aid}/run", headers=h)
    assert r.status_code == 202, r.text
    # TestClient runs background tasks before returning, so the analysis is finished.
    detail = client.get(f"/api/analyses/{aid}", headers=h).json()
    assert detail["status"] == "completed", detail.get("error_message")
    res = client.get(f"/api/analyses/{aid}/result", headers=headers["viewer"]).json()
    assert res["model"]["version"] == "0.0.1" and len(res["model"]["sha256"]) == 64
    assert len(res["detections"]) >= 4 and "requires clinician review" in res["disclaimer"]
    for kind in ("overlay", "heatmap", "preview"):
        img = client.get(res["images"][kind], headers=h)
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    vis = client.get(f"/api/analyses/{aid}/visualization", headers=h).json()
    assert vis["intensity_grid"]["rows"] == 128 and len(vis["intensity_grid"]["values"]) == 128
    assert len(vis["cells"]) == len(res["detections"]) and "not a measured" in vis["note"]
    assert client.get("/ready").json()["model"] == "loaded"
    # review then re-run is refused
    assert client.post(f"/api/analyses/{aid}/review", headers=headers["clinician"],
                       json={"decision": "needs_follow_up"}).status_code == 201
    assert client.post(f"/api/analyses/{aid}/run", headers=h).status_code == 409


def test_several_images_give_one_combined_result(client, headers, model_file):
    h = headers["technician"]
    aid = _new_analysis(client, h, slide_png())
    for _ in range(2):
        r = client.post(f"/api/analyses/{aid}/upload", headers=h,
                        files={"file": ("field.png", slide_png(), "image/png")})
        assert r.status_code == 201, r.text
    image_ids = [i["id"] for i in client.get(f"/api/analyses/{aid}", headers=h).json()["images"]]
    assert len(image_ids) == 3
    assert client.post(f"/api/analyses/{aid}/run", headers=h).status_code == 202
    res = client.get(f"/api/analyses/{aid}/result", headers=headers["viewer"]).json()
    fields = res["fields"]
    assert [f["image_id"] for f in fields] == image_ids
    assert sum(f["cells"] for f in fields) == len(res["detections"])  # verdict uses every image's cells
    assert {d["image_id"] for d in res["detections"]} == set(image_ids)
    assert res["key_image_id"] in image_ids
    for f in fields:
        for kind in ("overlay", "heatmap", "preview"):
            img = client.get(f[kind], headers=h)
            assert img.status_code == 200 and img.headers["content-type"] == "image/png"
        vis = client.get(f"/api/generate-3d/{aid}?image_id={f['image_id']}", headers=h).json()
        assert len(vis["cells"]) == f["cells"]
    assert client.get(f"/api/analyses/{aid}/visualization?image_id=999999", headers=h).status_code == 404
    pdf = client.post(f"/api/reports/{aid}", headers=headers["clinician"])
    assert pdf.status_code in (200, 201), pdf.text


def test_remove_image_and_image_limit(client, headers, monkeypatch):
    h = headers["technician"]
    aid = _new_analysis(client, h, image_bytes())
    img_id = client.get(f"/api/analyses/{aid}", headers=h).json()["images"][0]["id"]
    assert client.delete(f"/api/analyses/{aid}/images/{img_id}", headers=headers["viewer"]).status_code == 403
    assert client.delete(f"/api/analyses/{aid}/images/{img_id}", headers=h).status_code == 204
    detail = client.get(f"/api/analyses/{aid}", headers=h).json()
    assert detail["images"] == [] and detail["status"] == "pending"
    assert client.delete(f"/api/analyses/{aid}/images/{img_id}", headers=h).status_code == 404
    monkeypatch.setattr(settings, "MAX_IMAGES_PER_ANALYSIS", 2)
    for expected in (201, 201, 409):
        r = client.post(f"/api/analyses/{aid}/upload", headers=h, files={"file": ("a.png", image_bytes(), "image/png")})
        assert r.status_code == expected


def test_corrupt_model_marks_analysis_failed(client, headers, tmp_path, monkeypatch):
    bad = tmp_path / "bad.pt"
    bad.write_bytes(b"not a checkpoint")
    monkeypatch.setattr(settings, "MODEL_PATH", bad)
    model_service.reset_cache()
    h = headers["technician"]
    aid = _new_analysis(client, h, image_bytes())
    client.post(f"/api/analyses/{aid}/run", headers=h)
    detail = client.get(f"/api/analyses/{aid}", headers=h).json()
    assert detail["status"] == "failed" and "Model" in detail["error_message"]
    model_service.reset_cache()


def test_checksum_mismatch_is_unavailable(client, headers, model_file, monkeypatch):
    monkeypatch.setattr(settings, "MODEL_SHA256", "0" * 64)
    model_service.reset_cache()
    h = headers["technician"]
    aid = _new_analysis(client, h, image_bytes())
    r = client.post(f"/api/analyses/{aid}/run", headers=h)
    assert r.status_code == 503 and "checksum" in r.json()["error"]["details"]["reason"]


def test_reports(client, headers, model_file):
    h = headers["technician"]
    aid = _new_analysis(client, h, slide_png())
    assert client.post(f"/api/reports/{aid}", headers=h).status_code == 409  # not run yet
    client.post(f"/api/analyses/{aid}/run", headers=h)
    prelim = client.post(f"/api/reports/{aid}", headers=h)
    assert prelim.status_code == 201 and "PRELIMINARY" in prelim.json()["status"]
    assert client.post(f"/api/reports/{aid}", headers=headers["viewer"]).status_code == 403
    client.post(f"/api/analyses/{aid}/review", headers=headers["clinician"],
                json={"decision": "confirmed", "comments": "Agree with AI finding"})
    final = client.post(f"/api/reports/{aid}", headers=h).json()
    assert final["status"] == "CLINICIAN CONFIRMED" and final["patient_name"] == "Asha"
    pdf = client.get(f"/api/reports/{final['id']}/download", headers=headers["viewer"])
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and len(pdf.content) > 5000
    from pypdf import PdfReader
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
    assert final["report_code"] in text and "Agree with AI finding" in text and "requires clinician review" in text
    lst = client.get("/api/reports?q=asha", headers=h).json()
    assert lst["total"] == 2
