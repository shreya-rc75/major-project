"""Dashboard statistics computed from real data."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.deps import get_current_user
from app.models import Analysis, AnalysisResult, AnalysisStatus, Patient, User
from app.schemas import DashboardStats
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
    return DashboardStats(
        total_patients=db.query(func.count(Patient.id)).scalar() or 0,
        total_analyses=sum(by_status.values()),
        analyses_by_status={s.value: by_status.get(s, 0) for s in AnalysisStatus},
        findings_by_label={k.value: v for k, v in by_label.items()},
        awaiting_review=by_status.get(AnalysisStatus.COMPLETED, 0),
        recent_analyses=[analysis_summary(a) for a in recent],
    )
