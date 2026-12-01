"""Dashboard statistics computed from real data."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.ai import progression
from app.database import get_db
from app.deps import get_current_user
from app.models import Analysis, AnalysisResult, AnalysisStatus, Patient, RiskAssessment, User
from app.schemas import DashboardStats, PatientRiskRow
from app.services.serializers import analysis_summary

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats", response_model=DashboardStats)
def stats(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    active = Analysis.is_deleted.is_(False)
    by_status = dict(db.query(Analysis.status, func.count()).filter(active).group_by(Analysis.status).all())
    by_label = dict(
        db.query(AnalysisResult.overall_label, func.count())
        .join(Analysis, Analysis.id == AnalysisResult.analysis_id)
        .filter(active)
        .group_by(AnalysisResult.overall_label)
        .all()
    )
    recent = (
        db.query(Analysis)
        .options(selectinload(Analysis.patient), selectinload(Analysis.result))
        .filter(active)
        .order_by(Analysis.id.desc())
        .limit(5)
        .all()
    )
    # Latest risk assessment per patient
    latest_ids = db.query(func.max(RiskAssessment.id)).group_by(RiskAssessment.patient_id).subquery()
    by_risk = dict(db.query(RiskAssessment.category, func.count())
                   .filter(RiskAssessment.id.in_(db.query(latest_ids))).group_by(RiskAssessment.category).all())
    by_stage = dict(
        db.query(AnalysisResult.overall_stage, func.count())
        .join(Analysis, Analysis.id == AnalysisResult.analysis_id)
        .filter(active, AnalysisResult.overall_stage.isnot(None))
        .group_by(AnalysisResult.overall_stage).all()
    )
    latest = (db.query(RiskAssessment).options(selectinload(RiskAssessment.patient))
              .filter(RiskAssessment.id.in_(db.query(latest_ids)))
              .order_by(RiskAssessment.probability.desc()).limit(10).all())
    patient_risks = [_with_future_stage(db, _risk_row(r)) for r in latest if r.patient is not None]
    visual = (db.query(Analysis.id).filter(active, Analysis.status.in_([AnalysisStatus.COMPLETED, AnalysisStatus.REVIEWED]))
              .order_by(Analysis.id.desc()).first())
    return DashboardStats(
        patient_risks=patient_risks,
        latest_visual_analysis_id=visual[0] if visual else None,
        risk_by_category={k: by_risk.get(k, 0) for k in ("low", "moderate", "high")},
        findings_by_stage=by_stage,
        total_patients=db.query(func.count(Patient.id)).scalar() or 0,
        total_analyses=sum(by_status.values()),
        analyses_by_status={s.value: by_status.get(s, 0) for s in AnalysisStatus},
        findings_by_label={k.value: v for k, v in by_label.items()},
        awaiting_review=by_status.get(AnalysisStatus.COMPLETED, 0),
        recent_analyses=[analysis_summary(a) for a in recent],
    )


def _risk_row(r: RiskAssessment) -> PatientRiskRow:
    proj = {p.get("years"): p.get("probability") for p in (r.result or {}).get("projections", [])}
    return PatientRiskRow(
        patient_id=r.patient_id, patient_code=r.patient.patient_code, patient_name=r.patient.full_name,
        probability=r.probability, category=r.category, risk_5y=proj.get(5), risk_10y=proj.get(10),
        assessed_at=r.created_at,
    )


def _with_future_stage(db: Session, row: PatientRiskRow) -> PatientRiskRow:
    """Add the image-based current stage and the 5-year future stage, when the patient has a result."""
    res = (db.query(AnalysisResult).join(Analysis, Analysis.id == AnalysisResult.analysis_id)
           .filter(Analysis.patient_id == row.patient_id, Analysis.is_deleted.is_(False))
           .order_by(Analysis.id.desc()).first())
    if res is None:
        return row
    label = res.overall_label.value if hasattr(res.overall_label, "value") else res.overall_label
    stage = "NILM" if label == "normal" else res.overall_stage
    if label == "inconclusive" or not stage:
        return row
    five = progression.project(stage, label, row.probability, horizons=(5,))["horizons"][0]
    row.current_stage, row.future_stage_5y, row.hsil_or_worse_5y = stage, five["most_likely"], five["hsil_or_worse"]
    return row
