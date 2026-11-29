"""Model availability and the cached inference engine.

Until a trained checkpoint exists at MODEL_PATH (and torch is installed), analysis requests
fail with a clear 503 instead of returning fabricated results.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.core.errors import APIError

logger = logging.getLogger(__name__)
MODEL_UNAVAILABLE = "Model not available — train the model first (see ml/README)"
_engine_lock = threading.Lock()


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
    try:
        import torch  # noqa: F401
        import torchvision  # noqa: F401
    except ImportError:
        return {"available": False, "reason": "PyTorch not installed (pip install -r requirements-ml.txt)"}
    digest = _sha256(path)
    if settings.MODEL_SHA256 and digest != settings.MODEL_SHA256:
        return {"available": False, "reason": "Model checksum does not match MODEL_SHA256"}
    return {"available": True, "path": str(path), "sha256": digest}


def require_model() -> dict:
    status = model_status()
    if not status["available"]:
        raise APIError(503, MODEL_UNAVAILABLE, details={"reason": status["reason"]})
    return status


@lru_cache(maxsize=1)
def _load_engine(path: str, sha256: str):
    from app.ai.engine import InferenceEngine

    logger.info("Loading model from %s", path)
    return InferenceEngine(path, sha256)


def get_engine():
    status = require_model()
    with _engine_lock:
        try:
            return _load_engine(status["path"], status["sha256"])
        except Exception as exc:
            logger.exception("Failed to load model")
            raise APIError(503, MODEL_UNAVAILABLE, details={"reason": f"Model failed to load: {exc}"}) from exc


def reset_cache() -> None:
    """Forget cached status/engine (used by tests and after replacing the model file)."""
    model_status.cache_clear()
    _load_engine.cache_clear()
