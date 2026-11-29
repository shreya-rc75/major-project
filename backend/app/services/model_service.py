"""Model availability checks.

Real inference (segmentation, classification, Grad-CAM) is added in the model-integration
milestone. Until a trained checkpoint exists at MODEL_PATH, analysis requests fail with a
clear 503 instead of returning fabricated results.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.core.errors import APIError

MODEL_UNAVAILABLE = "Model not available — train the model first (see ml/README)"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=1)
def model_status() -> dict:
    path = Path(settings.MODEL_PATH)
    if not path.is_file():
        return {"available": False, "reason": f"No model file at {path}"}
    digest = _sha256(path)
    if settings.MODEL_SHA256 and digest != settings.MODEL_SHA256:
        return {"available": False, "reason": "Model checksum does not match MODEL_SHA256"}
    return {"available": True, "path": str(path), "sha256": digest}


def require_model() -> dict:
    status = model_status()
    if not status["available"]:
        raise APIError(503, MODEL_UNAVAILABLE, details={"reason": status["reason"]})
    return status
