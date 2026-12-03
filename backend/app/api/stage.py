"""Team-plan endpoints: stateless lesion-stage prediction and 3D data."""

import time

import numpy as np
from fastapi import APIRouter, Depends, File, UploadFile
from PIL import Image as PILImage
from sqlalchemy.orm import Session

from app.ai import progression
from app.ai_constants import STAGE_NAMES
from app.api.analyses import get_analysis_or_404, get_visualization
from app.core.config import settings
from app.core.errors import APIError
from app.database import get_db
from app.deps import get_current_user
from app.models import RiskAssessment, User
from app.schemas import AI_DISCLAIMER, ProgressionInput, ProgressionOut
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
def generate_3d(analysis_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                image_id: int | None = None):
    """3D viewer data for a completed analysis (same as /analyses/{id}/visualization); image_id picks an image."""
    get_analysis_or_404(db, analysis_id)
    return get_visualization(analysis_id, user, db, image_id)


@router.post("/predict-progression", response_model=ProgressionOut)
def predict_progression(body: ProgressionInput, _: User = Depends(get_current_user)):
    """Future stage prediction from a given current stage (and optional risk score), nothing saved."""
    return progression.project(body.stage, risk_probability=body.risk_probability)


@router.get("/analyses/{analysis_id}/progression", response_model=ProgressionOut)
def analysis_progression(analysis_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Future stage prediction for a completed analysis, using the patient's latest risk assessment."""
    analysis = get_analysis_or_404(db, analysis_id)
    result = analysis.result
    if result is None:
        raise APIError(409, "Run the analysis first: the future stage starts from the detected stage", "not_ready")
    label = result.overall_label.value if hasattr(result.overall_label, "value") else result.overall_label
    if label == "inconclusive" and not result.overall_stage:
        raise APIError(409, "The image result is inconclusive, so no starting stage is available", "inconclusive")
    latest = (db.query(RiskAssessment).filter(RiskAssessment.patient_id == analysis.patient_id)
              .order_by(RiskAssessment.id.desc()).first())
    stage = result.overall_stage if label != "normal" else "NILM"
    return progression.project(stage, label, latest.probability if latest else None)
