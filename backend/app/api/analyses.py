"""Analysis lifecycle: create → upload image → run model → result → clinician review."""

import json
from datetime import date, datetime, time, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.ai_constants import STAGE_SCALE
from app.core.config import settings
from app.core.errors import APIError
from app.database import get_db
from app.deps import admin_only, audit, can_review, can_write_patients, get_current_user
from app.models import (
    Analysis,
    AnalysisStatus,
    AuditEvent,
    FindingLabel,
    Image,
    Patient,
    ReviewDecision,
    Specimen,
    User,
)
from app.schemas import (
    AI_DISCLAIMER,
    AnalysisCreate,
    AnalysisOut,
    AnalysisSummary,
    AuditOut,
    ImageOut,
    Page,
    ReviewIn,
    ReviewOut,
    UploadOut,
)
from app.services import analysis_runner, model_service, storage
from app.services.serializers import analysis_detail, analysis_summary

router = APIRouter(prefix="/analyses", tags=["analyses"])


def get_analysis_or_404(db: Session, analysis_id: int) -> Analysis:
    analysis = (
        db.query(Analysis)
        .options(
            selectinload(Analysis.patient),
            selectinload(Analysis.images),
            selectinload(Analysis.result),
            selectinload(Analysis.detections),
            selectinload(Analysis.model_runs),
            selectinload(Analysis.reviews).selectinload(ReviewDecision.reviewer),
        )
        .filter(Analysis.id == analysis_id, Analysis.is_deleted.is_(False))
        .first()
    )
    if not analysis:
        raise APIError(404, "Analysis not found")
    return analysis


@router.post("", response_model=AnalysisOut, status_code=201)
def create_analysis(payload: AnalysisCreate, request: Request, user: User = Depends(can_write_patients),
                    db: Session = Depends(get_db)):
    patient = db.get(Patient, payload.patient_id)
    if not patient:
        raise APIError(404, "Patient not found")

    specimen_id = payload.specimen_id
    if specimen_id is not None:
        specimen = db.get(Specimen, specimen_id)
        if not specimen or specimen.patient_id != patient.id:
            raise APIError(400, "Specimen does not belong to this patient")
    elif payload.specimen is not None:
        specimen = Specimen(patient_id=patient.id, **payload.specimen.model_dump())
        db.add(specimen)
        db.flush()
        specimen_id = specimen.id

    analysis = Analysis(patient_id=patient.id, specimen_id=specimen_id, created_by_id=user.id)
    db.add(analysis)
    db.flush()
    audit(db, "analysis_created", user=user, entity_type="analysis", entity_id=analysis.id, request=request,
          details={"patient_id": patient.id})
    db.commit()
    return analysis_detail(get_analysis_or_404(db, analysis.id))


@router.get("", response_model=Page[AnalysisSummary])
def list_analyses(
    status: AnalysisStatus | None = None,
    patient_id: int | None = None,
    q: str | None = Query(None, max_length=100, description="Search patient name or code"),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Analysis)
        .join(Patient)
        .options(selectinload(Analysis.patient), selectinload(Analysis.result))
        .filter(Analysis.is_deleted.is_(False))
    )
    if status:
        query = query.filter(Analysis.status == status)
    if patient_id:
        query = query.filter(Analysis.patient_id == patient_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(Patient.full_name.ilike(like), Patient.patient_code.ilike(like)))
    if date_from:
        query = query.filter(Analysis.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        query = query.filter(Analysis.created_at <= datetime.combine(date_to, time.max, tzinfo=timezone.utc))
    total = query.count()
    ordering = Analysis.id.asc() if order == "asc" else Analysis.id.desc()
    items = query.order_by(ordering).offset((page - 1) * size).limit(size).all()
    return Page(items=[analysis_summary(a) for a in items], total=total, page=page, size=size)


@router.get("/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return analysis_detail(get_analysis_or_404(db, analysis_id))


@router.delete("/{analysis_id}", status_code=204)
def delete_analysis(analysis_id: int, request: Request, user: User = Depends(admin_only),
                    db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    analysis.is_deleted = True
    audit(db, "analysis_deleted", user=user, entity_type="analysis", entity_id=analysis.id, request=request)
    db.commit()


@router.post("/{analysis_id}/upload", response_model=UploadOut, status_code=201)
async def upload_image(analysis_id: int, request: Request, file: UploadFile = File(...),
                       user: User = Depends(can_write_patients), db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    if analysis.status not in (AnalysisStatus.PENDING, AnalysisStatus.UPLOADED, AnalysisStatus.FAILED):
        raise APIError(409, f"Cannot upload an image while the analysis is '{analysis.status.value}'")
    if len(analysis.images) >= settings.MAX_IMAGES_PER_ANALYSIS:
        raise APIError(409, f"An analysis can hold at most {settings.MAX_IMAGES_PER_ANALYSIS} images")

    # Read at most limit+1 bytes so an oversized upload is rejected without reading it all.
    data = await file.read(settings.max_upload_bytes + 1)
    stored = storage.save_upload(data, analysis.id)

    image = Image(
        analysis_id=analysis.id,
        stored_path=stored.stored_path,
        original_filename=(file.filename or "upload")[:256],
        mime_type=stored.mime_type,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        width=stored.width,
        height=stored.height,
        quality=stored.quality,
        uploaded_by_id=user.id,
    )
    db.add(image)
    analysis.status = AnalysisStatus.UPLOADED
    analysis.error_message = None
    db.flush()
    audit(db, "image_uploaded", user=user, entity_type="analysis", entity_id=analysis.id, request=request,
          details={"image_id": image.id, "sha256": stored.sha256, "quality": stored.quality})
    db.commit()
    db.refresh(image)
    return UploadOut(image=ImageOut.model_validate(image), warnings=stored.warnings, status=analysis.status)


@router.delete("/{analysis_id}/images/{image_id}", status_code=204)
def delete_image(analysis_id: int, image_id: int, request: Request, user: User = Depends(can_write_patients),
                 db: Session = Depends(get_db)):
    """Remove one uploaded image before the analysis is run."""
    analysis = get_analysis_or_404(db, analysis_id)
    if analysis.status not in (AnalysisStatus.PENDING, AnalysisStatus.UPLOADED, AnalysisStatus.FAILED):
        raise APIError(409, f"Images can't be removed while the analysis is '{analysis.status.value}'")
    image = next((i for i in analysis.images if i.id == image_id), None)
    if image is None:
        raise APIError(404, "Image not found in this analysis")
    path = storage.resolve_stored(image.stored_path)
    db.delete(image)
    db.flush()
    db.refresh(analysis)
    if not analysis.images:
        analysis.status = AnalysisStatus.PENDING
    audit(db, "image_removed", user=user, entity_type="analysis", entity_id=analysis.id, request=request,
          details={"image_id": image_id})
    db.commit()
    path.unlink(missing_ok=True)


@router.post("/{analysis_id}/run", status_code=202)
def run_analysis(analysis_id: int, request: Request, background: BackgroundTasks,
                 user: User = Depends(can_write_patients), db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    if not analysis.images:
        raise APIError(409, "Upload an image before running the analysis")
    if analysis.status == AnalysisStatus.PROCESSING:
        raise APIError(409, "Analysis is already running")
    if analysis.status == AnalysisStatus.REVIEWED:
        raise APIError(409, "Analysis has already been reviewed; create a new analysis to re-run")
    model_service.require_model()  # 503 with a clear message until a trained model exists
    analysis.status = AnalysisStatus.PROCESSING
    analysis.error_message = None
    audit(db, "analysis_started", user=user, entity_type="analysis", entity_id=analysis.id, request=request)
    db.commit()
    background.add_task(analysis_runner.run_analysis, analysis.id, user.id)
    return {"analysis_id": analysis.id, "status": AnalysisStatus.PROCESSING}


def _result_or_409(analysis: Analysis):
    if analysis.status not in (AnalysisStatus.COMPLETED, AnalysisStatus.REVIEWED) or not analysis.result:
        raise APIError(409, f"No result yet (status: {analysis.status.value})")
    return analysis.result


@router.get("/{analysis_id}/result")
def get_result(analysis_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    r = _result_or_409(analysis)
    run = analysis.model_runs[-1] if analysis.model_runs else None
    detections = sorted(analysis.detections, key=lambda d: d.id)
    return {
        "analysis_id": analysis.id,
        "status": analysis.status,
        "overall_label": r.overall_label,
        "overall_confidence": r.overall_confidence,
        "uncertain": r.overall_label == FindingLabel.INCONCLUSIVE,
        "class_probabilities": r.class_probabilities,
        "overall_stage": r.overall_stage,
        "stage_probabilities": r.stage_probabilities,
        "detections": [
            {"id": i, "label": d.label, "stage": d.stage, "confidence": d.confidence,
             "bbox": [d.bbox_x, d.bbox_y, d.bbox_w, d.bbox_h], "image_id": d.image_id}
            for i, d in enumerate(detections, 1)
        ],
        "cell_counts": {lbl.value: sum(d.label == lbl for d in detections) for lbl in FindingLabel},
        "stage_counts": ({s: sum(d.stage == s for d in detections) for s in STAGE_SCALE}
                         if any(d.stage for d in detections) else None),
        "fields": _fields(analysis, r),
        "key_image_id": _key_image_id(analysis, r),
        "images": {
            "original": f"/api/files/images/{_key_image_id(analysis, r)}" if analysis.images else None,
            "overlay": f"/api/files/analyses/{analysis.id}/overlay" if r.overlay_path else None,
            "heatmap": f"/api/files/analyses/{analysis.id}/heatmap" if r.heatmap_path else None,
            "preview": f"/api/files/analyses/{analysis.id}/preview" if r.overlay_path else None,
        },
        "model": {"name": run.model_name, "version": run.model_version, "sha256": run.model_sha256,
                  "inference_ms": run.inference_ms} if run else None,
        "completed_at": r.created_at,
        "disclaimer": AI_DISCLAIMER,
    }


def _key_image_id(analysis: Analysis, r) -> int | None:
    """The image shown by default: the one whose artefacts the result points at."""
    for f in r.fields or []:
        if f.get("overlay_path") == r.overlay_path:
            return f["image_id"]
    return analysis.images[-1].id if analysis.images else None


def _fields(analysis: Analysis, r) -> list[dict]:
    """Per-image results with their file URLs (results made before multi-image support have one)."""
    base = f"/api/files/analyses/{analysis.id}/fields"
    if not r.fields:
        img = analysis.images[-1] if analysis.images else None
        return [{"image_id": img.id if img else None, "filename": img.original_filename if img else None,
                 "overall_label": r.overall_label, "overall_stage": r.overall_stage,
                 "cells": len(analysis.detections),
                 "abnormal_cells": sum(d.label in (FindingLabel.LOW_GRADE, FindingLabel.HIGH_GRADE)
                                       for d in analysis.detections),
                 "original": f"/api/files/images/{img.id}" if img else None,
                 "overlay": f"/api/files/analyses/{analysis.id}/overlay",
                 "heatmap": f"/api/files/analyses/{analysis.id}/heatmap",
                 "preview": f"/api/files/analyses/{analysis.id}/preview"}]
    keep = ("image_id", "filename", "overall_label", "overall_confidence", "overall_stage", "cells",
            "abnormal_cells", "high_grade_cells")
    return [{k: f.get(k) for k in keep} | {
        "original": f"/api/files/images/{f['image_id']}",
        "overlay": f"{base}/{f['image_id']}/overlay",
        "heatmap": f"{base}/{f['image_id']}/heatmap",
        "preview": f"{base}/{f['image_id']}/preview",
    } for f in r.fields]


@router.get("/{analysis_id}/visualization")
def get_visualization(analysis_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db),
                      image_id: int | None = None):
    analysis = get_analysis_or_404(db, analysis_id)
    r = _result_or_409(analysis)
    rel = r.visualization_path
    if image_id is not None:
        field = next((f for f in r.fields or [] if f["image_id"] == image_id), None)
        if field is None:
            raise APIError(404, "No result for that image in this analysis")
        rel = field["visualization_path"]
    if not rel:
        raise APIError(404, "No visualization data for this analysis")
    path = storage.resolve_stored(rel)
    if not path.is_file():
        raise APIError(404, "Visualization file missing on server")
    return json.loads(path.read_text())


@router.post("/{analysis_id}/review", response_model=ReviewOut, status_code=201)
def review_analysis(analysis_id: int, payload: ReviewIn, request: Request, user: User = Depends(can_review),
                    db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    if analysis.status not in (AnalysisStatus.COMPLETED, AnalysisStatus.REVIEWED):
        raise APIError(409, "Only completed analyses can be reviewed")
    review = ReviewDecision(analysis_id=analysis.id, reviewer_id=user.id, **payload.model_dump())
    db.add(review)
    analysis.status = AnalysisStatus.REVIEWED
    db.flush()
    audit(db, "analysis_reviewed", user=user, entity_type="analysis", entity_id=analysis.id, request=request,
          details={"decision": payload.decision.value,
                   "corrected_label": payload.corrected_label.value if payload.corrected_label else None})
    db.commit()
    db.refresh(review)
    return {**ReviewOut.model_validate(review).model_dump(), "reviewer_name": user.full_name}


@router.get("/{analysis_id}/audit", response_model=list[AuditOut])
def analysis_audit(analysis_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_analysis_or_404(db, analysis_id)
    return (
        db.query(AuditEvent)
        .filter(AuditEvent.entity_type == "analysis", AuditEvent.entity_id == str(analysis_id))
        .order_by(AuditEvent.id)
        .all()
    )
