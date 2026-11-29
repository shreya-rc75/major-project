"""Helpers that turn ORM objects into API dicts with joined fields."""

from app.models import Analysis
from app.schemas import AnalysisOut, AnalysisSummary, ReviewOut


def analysis_summary(a: Analysis) -> dict:
    data = AnalysisSummary.model_validate(a, from_attributes=True).model_dump()
    data["patient_code"] = a.patient.patient_code if a.patient else None
    data["patient_name"] = a.patient.full_name if a.patient else None
    if a.result:
        data["overall_label"] = a.result.overall_label
        data["overall_confidence"] = a.result.overall_confidence
    return data


def analysis_detail(a: Analysis) -> dict:
    data = AnalysisOut.model_validate(a, from_attributes=True).model_dump()
    data.update(analysis_summary(a))
    data["reviews"] = [
        {**ReviewOut.model_validate(r, from_attributes=True).model_dump(),
         "reviewer_name": r.reviewer.full_name if r.reviewer else None}
        for r in a.reviews
    ]
    return data
