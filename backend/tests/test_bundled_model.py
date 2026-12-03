"""The model shipped in ml/models/model.pt loads and analyses a real Pap-smear image."""

from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "ml/models/model.pt"
IMAGE = Path(__file__).parent / "fixtures/riva/HSIL_1003_1.png"

torch = pytest.importorskip("torch")


@pytest.mark.skipif(not MODEL.exists(), reason="bundled model absent")
def test_bundled_model_flags_real_high_grade_image():
    from PIL import Image

    from app.ai.engine import InferenceEngine

    engine = InferenceEngine(MODEL)
    assert engine.is_stage_model and engine.classes == ["NILM", "LSIL", "HSIL"]
    result = engine.analyze(np.array(Image.open(IMAGE).convert("RGB")))
    assert result["overall_label"] == "high_grade"
    assert result["overall_stage"] == "HSIL"


@pytest.mark.skipif(not MODEL.exists(), reason="bundled model absent")
def test_bundled_model_calls_normal_smear_normal():
    """48 cytologist-labelled normal cells from SIPaKMeD's held-out test split (not used in training)."""
    from PIL import Image

    from app.ai.engine import InferenceEngine

    engine = InferenceEngine(MODEL)
    rgb = np.array(Image.open(Path(__file__).parent / "fixtures/normal_cells_sipakmed.png").convert("RGB"))
    assert engine.analyze(rgb)["overall_label"] == "normal"


@pytest.mark.skipif(not MODEL.exists(), reason="bundled model absent")
def test_future_stage_for_real_high_grade_analysis(client, headers, monkeypatch):
    from app.core.config import settings
    from app.services import model_service

    monkeypatch.setattr(settings, "MODEL_PATH", MODEL)
    monkeypatch.setattr(settings, "MODEL_SHA256", None)
    model_service.reset_cache()
    try:
        h = headers["technician"]
        pid = client.post("/api/patients", headers=h, json={"full_name": "Real HSIL"}).json()["id"]
        client.post(f"/api/patients/{pid}/risk-assessments", headers=h, json={"age": 35, "hpv_history": 1})
        aid = client.post("/api/analyses", headers=h, json={"patient_id": pid}).json()["id"]
        client.post(f"/api/analyses/{aid}/upload", headers=h, files={"file": ("h.png", IMAGE.read_bytes(), "image/png")})
        client.post(f"/api/analyses/{aid}/run", headers=h)
        fut = client.get(f"/api/analyses/{aid}/progression", headers=h).json()
        assert fut["start_stage"] == "HSIL" and fut["risk_probability"] is not None
        cancer = [x["cancer"] for x in fut["horizons"]]
        assert cancer == sorted(cancer) and cancer[-1] > 0.05
        rows = client.get("/api/dashboard/stats", headers=h).json()["patient_risks"]
        row = next(r for r in rows if r["patient_id"] == pid)
        assert row["current_stage"] == "HSIL" and row["future_stage_5y"] in ("HSIL", "SCC", "NILM", "LSIL")
        assert 0 < row["hsil_or_worse_5y"] <= 1
    finally:
        model_service.reset_cache()
