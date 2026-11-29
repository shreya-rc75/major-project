"""Patient records."""

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import asc, desc, or_
from sqlalchemy.orm import Session, selectinload

from app.core.errors import APIError
from app.database import get_db
from app.deps import audit, can_write_patients, get_current_user
from app.models import Analysis, Patient, Specimen, User
from app.schemas import (
    Page,
    PatientCreate,
    PatientDetail,
    PatientOut,
    PatientUpdate,
    SpecimenIn,
    SpecimenOut,
)
from app.services.serializers import analysis_summary

router = APIRouter(prefix="/patients", tags=["patients"])

SORT_FIELDS = {
    "created_at": Patient.created_at,
    "full_name": Patient.full_name,
    "patient_code": Patient.patient_code,
}


def _new_patient_code(db: Session) -> str:
    year = datetime.now(timezone.utc).year
    while True:
        code = f"PT-{year}-{secrets.token_hex(3).upper()}"
        if not db.query(Patient.id).filter(Patient.patient_code == code).first():
            return code


def get_patient_or_404(db: Session, patient_id: int) -> Patient:
    patient = db.get(Patient, patient_id)
    if not patient:
        raise APIError(404, "Patient not found")
    return patient


@router.post("", response_model=PatientOut, status_code=201)
def create_patient(payload: PatientCreate, request: Request, user: User = Depends(can_write_patients),
                   db: Session = Depends(get_db)):
    code = (payload.patient_code or "").strip() or _new_patient_code(db)
    if db.query(Patient.id).filter(Patient.patient_code == code).first():
        raise APIError(409, f"Patient code '{code}' is already in use")
    data = payload.model_dump(exclude={"patient_code"})
    patient = Patient(**data, patient_code=code, created_by_id=user.id)
    db.add(patient)
    db.flush()
    audit(db, "patient_created", user=user, entity_type="patient", entity_id=patient.id, request=request)
    db.commit()
    db.refresh(patient)
    return patient


@router.get("", response_model=Page[PatientOut])
def list_patients(
    q: str | None = Query(None, max_length=100, description="Search name, patient code or phone"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    sort: str = Query("created_at", pattern="^(created_at|full_name|patient_code)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Patient)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(Patient.full_name.ilike(like), Patient.patient_code.ilike(like),
                                 Patient.phone.ilike(like)))
    total = query.count()
    direction = asc if order == "asc" else desc
    items = query.order_by(direction(SORT_FIELDS[sort]), Patient.id).offset((page - 1) * size).limit(size).all()
    return Page(items=items, total=total, page=page, size=size)


@router.get("/{patient_id}", response_model=PatientDetail)
def get_patient(patient_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    patient = (
        db.query(Patient)
        .options(selectinload(Patient.specimens), selectinload(Patient.analyses).selectinload(Analysis.result))
        .filter(Patient.id == patient_id)
        .first()
    )
    if not patient:
        raise APIError(404, "Patient not found")
    detail = PatientDetail.model_validate(patient, from_attributes=True).model_dump()
    detail["analyses"] = [
        analysis_summary(a) for a in sorted(patient.analyses, key=lambda a: a.id, reverse=True) if not a.is_deleted
    ]
    return detail


@router.patch("/{patient_id}", response_model=PatientOut)
def update_patient(patient_id: int, payload: PatientUpdate, request: Request,
                   user: User = Depends(can_write_patients), db: Session = Depends(get_db)):
    patient = get_patient_or_404(db, patient_id)
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(patient, key, value)
    audit(db, "patient_updated", user=user, entity_type="patient", entity_id=patient.id, request=request,
          details={"fields": sorted(changes)})
    db.commit()
    db.refresh(patient)
    return patient


@router.post("/{patient_id}/specimens", response_model=SpecimenOut, status_code=201)
def add_specimen(patient_id: int, payload: SpecimenIn, request: Request,
                 user: User = Depends(can_write_patients), db: Session = Depends(get_db)):
    get_patient_or_404(db, patient_id)
    specimen = Specimen(patient_id=patient_id, **payload.model_dump())
    db.add(specimen)
    db.flush()
    audit(db, "specimen_created", user=user, entity_type="specimen", entity_id=specimen.id, request=request)
    db.commit()
    db.refresh(specimen)
    return specimen
