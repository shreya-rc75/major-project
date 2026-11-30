"""Team-plan endpoints: stateless lesion-stage prediction and 3D data."""

import time

import numpy as np
from fastapi import APIRouter, Depends, File, UploadFile
from PIL import Image as PILImage
from sqlalchemy.orm import Session

from app.ai_constants import STAGE_NAMES
from app.api.analyses import get_analysis_or_404, get_visualization
from app.core.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas import AI_DISCLAIMER
from app.services import model_service, storage

router = APIRouter(tags=["stage"])


@router.post("/predict-stage")
async def predict_stage(file: UploadFile = File(...), _: User = Depends(get_current_user)):
    """Run the model on one image without saving anything (quick checks / integration tests).
    For patient work use the analysis workflow, which stores results, reviews and audit history."""
    engine = model_service.get_engine()
    data = await file.read(settings.max_upload_bytes + 1)
    stored_check = storage.validate_image_bytes(data)  # same type/size/pixel checks as uploads
    with PILImage.open(stored_check) as img:
        rgb = np.array(img.convert("RGB"))
    t0 = time.perf_counter()
    out = engine.analyze(rgb)
    cells = out["cells"]
    return {
        "overall_label": out["overall_label"],
        "overall_confidence": round(out["overall_confidence"], 4),
        "overall_stage": out.get("overall_stage"),
        "overall_stage_name": STAGE_NAMES.get(out.get("overall_stage")),
        "stage_probabilities": out.get("stage_probabilities"),
        "class_probabilities": out["class_probabilities"],
        "cells": [{"label": r.label, "stage": r.stage, "confidence": round(r.confidence, 4),
                   "bbox": [int(v) for v in r.cell.bbox]} for r in cells],
        "model": {"name": engine.name, "version": engine.version, "sha256": engine.sha256},
        "inference_ms": round((time.perf_counter() - t0) * 1000, 1),
        "disclaimer": AI_DISCLAIMER,
    }


@router.get("/generate-3d/{analysis_id}")
def generate_3d(analysis_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """3D viewer data for a completed analysis (same as /analyses/{id}/visualization)."""
    get_analysis_or_404(db, analysis_id)
    return get_visualization(analysis_id, user, db)
