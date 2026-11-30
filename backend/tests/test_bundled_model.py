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
