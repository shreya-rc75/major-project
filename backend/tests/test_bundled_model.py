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
