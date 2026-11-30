"""PDF reports for completed analyses."""

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session, selectinload

from app.api.analyses import get_analysis_or_404
from app.core.errors import APIError
from app.database import get_db
from app.deps import audit, can_write_patients, get_current_user
from app.models import Analysis, AnalysisStatus, Patient, Report, RiskAssessment, User
from app.schemas import Page, ReportOut
from app.services.report_pdf import build_pdf, report_status
from app.services.storage import resolve_stored

router = APIRouter(prefix="/reports", tags=["reports"])


def _out(rep: Report, analysis: Analysis | None) -> dict:
    data = ReportOut.model_validate(rep).model_dump()
    if analysis is not None:
        data.update(patient_code=analysis.patient.patient_code, patient_name=analysis.patient.full_name,
                    overall_label=analysis.result.overall_label if analysis.result else None)
    return data


@router.post("/{analysis_id}", response_model=ReportOut, status_code=201)
def create_report(analysis_id: int, request: Request, user: User = Depends(can_write_patients),
                  db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(db, analysis_id)
    if analysis.status not in (AnalysisStatus.COMPLETED, AnalysisStatus.REVIEWED) or not analysis.result:
        raise APIError(409, "Reports can only be generated for completed analyses")
    code = f"RPT-{datetime.now(timezone.utc):%Y%m%d}-{secrets.token_hex(3).upper()}"
    rel = f"reports/{code}.pdf"
    latest_risk = (db.query(RiskAssessment).filter(RiskAssessment.patient_id == analysis.patient_id)
                   .order_by(RiskAssessment.id.desc()).first())
    build_pdf(analysis, code, user.full_name, resolve_stored(rel), latest_risk)
    rep = Report(analysis_id=analysis.id, report_code=code, pdf_path=rel, status=report_status(analysis),
                 generated_by_id=user.id)
    db.add(rep)
    db.flush()
    audit(db, "report_generated", user=user, entity_type="analysis", entity_id=analysis.id, request=request,
          details={"report_code": code, "status": rep.status})
    db.commit()
    db.refresh(rep)
    return _out(rep, analysis)


@router.get("", response_model=Page[ReportOut])
def list_reports(
    analysis_id: int | None = None,
    q: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (db.query(Report).join(Analysis, Analysis.id == Report.analysis_id).join(Patient)
             .filter(Analysis.is_deleted.is_(False)))
    if analysis_id:
        query = query.filter(Report.analysis_id == analysis_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(Patient.full_name.ilike(like) | Patient.patient_code.ilike(like)
                             | Report.report_code.ilike(like))
    total = query.count()
    reps = query.order_by(Report.id.desc()).offset((page - 1) * size).limit(size).all()
    analyses = {a.id: a for a in db.query(Analysis).options(selectinload(Analysis.patient), selectinload(Analysis.result))
                .filter(Analysis.id.in_([r.analysis_id for r in reps])).all()}
    return Page(items=[_out(r, analyses.get(r.analysis_id)) for r in reps], total=total, page=page, size=size)


@router.get("/{report_id}/download")
def download_report(report_id: int, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    rep = db.get(Report, report_id)
    analysis = db.get(Analysis, rep.analysis_id) if rep else None
    if not rep or not analysis or analysis.is_deleted:
        raise APIError(404, "Report not found")
    path = resolve_stored(rep.pdf_path)
    if not path.is_file():
        raise APIError(404, "Report file missing on server")
    audit(db, "report_downloaded", user=user, entity_type="analysis", entity_id=rep.analysis_id, request=request,
          details={"report_code": rep.report_code})
    db.commit()
    return FileResponse(path, media_type="application/pdf", filename=f"{rep.report_code}.pdf",
                        headers={"Cache-Control": "private, no-store"})
