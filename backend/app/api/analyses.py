"""Analysis lifecycle: create → upload image → run model → result → clinician review."""

from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.errors import APIError
from app.database import get_db
from app.deps import admin_only, audit, can_review, can_write_patients, get_current_user
from app.models import (
    Analysis,
    AnalysisStatus,
    AuditEvent,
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
from app.services import model_service, storage
from app.services.serializers import analysis_detail, analysis_summary

router = APIRouter(prefix="/analyses", tags=["analyses"])


def get_analysis_or_404(db: Session, analysis_id: int) -> Analysis:
    analysis = (
        db.query(Analysis)
        .options(
            selectinload(Analysis.patient),
            selectinload(Analysis.images),
            selectinload(Analysis.result),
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


@router.post("/{analysis_id}/run", status_code=202)
def run_analysis(analysis_id: int, request: Request, user: User = Depends(can_write_patients),
                 db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    if not analysis.images:
        raise APIError(409, "Upload an image before running the analysis")
    if analysis.status == AnalysisStatus.PROCESSING:
        raise APIError(409, "Analysis is already running")
    model_service.require_model()  # 503 with a clear message until a trained model exists
    # Inference pipeline is implemented in the model-integration milestone.
    raise APIError(501, "Inference pipeline not implemented yet (model-integration milestone)")


@router.get("/{analysis_id}/result")
def get_result(analysis_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    if analysis.status not in (AnalysisStatus.COMPLETED, AnalysisStatus.REVIEWED) or not analysis.result:
        raise APIError(409, f"No result yet (status: {analysis.status.value})")
    r = analysis.result
    return {
        "analysis_id": analysis.id,
        "status": analysis.status,
        "overall_label": r.overall_label,
        "overall_confidence": r.overall_confidence,
        "class_probabilities": r.class_probabilities,
        "disclaimer": AI_DISCLAIMER,
    }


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
