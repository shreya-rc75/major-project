"""Risk prediction: current risk, 5/10-year projection and SHAP explanations from risk factors."""

from datetime import date

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.ai import risk as risk_model
from app.api.patients import get_patient_or_404
from app.database import get_db
from app.deps import audit, can_write_patients, get_current_user
from app.models import RiskAssessment, User
from app.schemas import RiskAssessmentOut, RiskInput

router = APIRouter(tags=["risk"])


@router.get("/risk/model")
def risk_model_info(_: User = Depends(get_current_user)):
    """Model metadata, validation metrics and the input fields (for building the form)."""
    return risk_model.model_info()


@router.post("/predict-risk")
def predict_risk(payload: RiskInput, _: User = Depends(get_current_user)):
    """Stateless risk estimate (nothing is stored)."""
    return risk_model.assess(payload.model_dump())


@router.post("/patients/{patient_id}/risk-assessments", response_model=RiskAssessmentOut, status_code=201)
def create_assessment(patient_id: int, payload: RiskInput, request: Request,
                      user: User = Depends(can_write_patients), db: Session = Depends(get_db)):
    get_patient_or_404(db, patient_id)
    inputs = payload.model_dump()
    result = risk_model.assess(inputs)
    row = RiskAssessment(
        patient_id=patient_id, inputs=inputs, probability=result["probability"], category=result["category"],
        result=result, model_name=result["model"]["name"], model_version=result["model"]["version"],
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    audit(db, "risk_assessed", user=user, entity_type="patient", entity_id=patient_id, request=request,
          details={"assessment_id": row.id, "probability": result["probability"], "category": result["category"]})
    db.commit()
    db.refresh(row)
    return row


@router.get("/patients/{patient_id}/risk-assessments", response_model=list[RiskAssessmentOut])
def list_assessments(patient_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_patient_or_404(db, patient_id)
    return (db.query(RiskAssessment).filter(RiskAssessment.patient_id == patient_id)
            .order_by(RiskAssessment.id.desc()).all())


def age_from_dob(dob: date | None) -> int | None:
    if not dob:
        return None
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
