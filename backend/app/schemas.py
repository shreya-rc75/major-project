"""Pydantic v2 request/response schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import AnalysisStatus, FindingLabel, ReviewOutcome, Role

T = TypeVar("T")

AI_DISCLAIMER = (
    "AI-assisted finding — requires clinician review. "
    "This tool is for research and education and is not a medical diagnosis."
)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    size: int


def _check_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(value.encode()) > 72:
        raise ValueError("Password must be at most 72 bytes")
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Password must contain letters and digits")
    return value


# ---------------- Users / auth ----------------
class UserOut(ORM):
    id: int
    email: EmailStr
    full_name: str
    role: Role
    is_active: bool
    totp_enabled: bool
    created_at: datetime
    last_login_at: datetime | None = None


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=256)
    password: str
    role: Role = Role.VIEWER

    _pw = field_validator("password")(classmethod(lambda cls, v: _check_password(v)))


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=256)
    role: Role | None = None
    is_active: bool | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class TwoFactorChallenge(BaseModel):
    requires_2fa: bool = True
    temp_token: str


class TwoFactorVerify(BaseModel):
    temp_token: str
    code: str


class TwoFactorSetupOut(BaseModel):
    otpauth_uri: str
    qr_png_base64: str


class TwoFactorCode(BaseModel):
    code: str


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str

    _pw = field_validator("new_password")(classmethod(lambda cls, v: _check_password(v)))


class PasswordChange(BaseModel):
    current_password: str
    new_password: str

    _pw = field_validator("new_password")(classmethod(lambda cls, v: _check_password(v)))


class Message(BaseModel):
    message: str


# ---------------- Patients ----------------
class PatientBase(BaseModel):
    full_name: str = Field(min_length=1, max_length=256)
    date_of_birth: date | None = None
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = None
    hpv_status: str | None = Field(default=None, pattern="^(positive|negative|unknown)$")
    clinical_notes: str | None = None

    @field_validator("date_of_birth")
    @classmethod
    def dob_not_future(cls, v):
        if v and v > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return v


class PatientCreate(PatientBase):
    patient_code: str | None = Field(default=None, max_length=64, description="Auto-generated if omitted")


class PatientUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=256)
    date_of_birth: date | None = None
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = None
    hpv_status: str | None = Field(default=None, pattern="^(positive|negative|unknown)$")
    clinical_notes: str | None = None


class PatientOut(PatientBase, ORM):
    id: int
    patient_code: str
    created_at: datetime
    updated_at: datetime


class SpecimenIn(BaseModel):
    specimen_type: str = Field(default="pap_smear", max_length=64)
    collection_date: date | None = None
    collected_by: str | None = Field(default=None, max_length=256)
    notes: str | None = None


class SpecimenOut(SpecimenIn, ORM):
    id: int
    patient_id: int
    created_at: datetime


# ---------------- Analyses ----------------
class AnalysisCreate(BaseModel):
    patient_id: int
    specimen: SpecimenIn | None = None
    specimen_id: int | None = None


class ImageOut(ORM):
    id: int
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    width: int
    height: int
    quality: dict | None = None
    created_at: datetime


class ReviewIn(BaseModel):
    decision: ReviewOutcome
    corrected_label: FindingLabel | None = None
    comments: str | None = Field(default=None, max_length=4000)


class ReviewOut(ORM):
    id: int
    decision: ReviewOutcome
    corrected_label: FindingLabel | None = None
    comments: str | None = None
    reviewer_id: int
    reviewer_name: str | None = None
    created_at: datetime


class AnalysisSummary(ORM):
    id: int
    patient_id: int
    patient_code: str | None = None
    patient_name: str | None = None
    status: AnalysisStatus
    overall_label: FindingLabel | None = None
    overall_confidence: float | None = None
    created_at: datetime
    updated_at: datetime


class AnalysisOut(AnalysisSummary):
    specimen: SpecimenOut | None = None
    images: list[ImageOut] = []
    reviews: list[ReviewOut] = []
    error_message: str | None = None


class PatientDetail(PatientOut):
    specimens: list[SpecimenOut] = []
    analyses: list[AnalysisSummary] = []


class UploadOut(BaseModel):
    image: ImageOut
    warnings: list[str]
    status: AnalysisStatus


class AuditOut(ORM):
    id: int
    user_id: int | None = None
    action: str
    entity_type: str | None = None
    entity_id: str | None = None
    details: dict | None = None
    created_at: datetime


class ProgressionInput(BaseModel):
    stage: Literal["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"]
    risk_probability: float | None = Field(default=None, ge=0, le=1)


class ProgressionHorizon(BaseModel):
    years: int
    probabilities: dict[str, float]
    most_likely: str
    hsil_or_worse: float
    cancer: float


class ProgressionOut(BaseModel):
    start_stage: str
    start_distribution: dict[str, float]
    risk_probability: float | None
    risk_multiplier: float
    risk_effect: str
    horizons: list[ProgressionHorizon]
    assumes: str


class PatientRiskRow(BaseModel):
    """Latest risk assessment of one patient, with the 5- and 10-year projections."""

    patient_id: int
    patient_code: str
    patient_name: str
    probability: float
    category: str
    risk_5y: float | None = None
    risk_10y: float | None = None
    assessed_at: datetime
    current_stage: str | None = None      # from the latest completed image analysis
    future_stage_5y: str | None = None    # most likely stage in 5 years without treatment
    hsil_or_worse_5y: float | None = None


class DashboardStats(BaseModel):
    total_patients: int
    total_analyses: int
    analyses_by_status: dict[str, int]
    findings_by_label: dict[str, int]
    awaiting_review: int
    recent_analyses: list[AnalysisSummary]
    risk_by_category: dict[str, int] = {}
    findings_by_stage: dict[str, int] = {}
    patient_risks: list[PatientRiskRow] = []
    latest_visual_analysis_id: int | None = None


class ReportOut(ORM):
    id: int
    analysis_id: int
    report_code: str
    status: str
    created_at: datetime
    patient_code: str | None = None
    patient_name: str | None = None
    overall_label: FindingLabel | None = None


# ---------------- Risk assessment ----------------
class RiskInput(BaseModel):
    """Clinical risk factors. Leave a field empty if unknown (population median is used)."""

    age: float = Field(ge=10, le=100)
    sexual_partners: float | None = Field(default=None, ge=0, le=100)
    first_intercourse_age: float | None = Field(default=None, ge=8, le=60)
    pregnancies: float | None = Field(default=None, ge=0, le=20)
    smokes: int | None = Field(default=None, ge=0, le=1)
    smoking_years: float | None = Field(default=None, ge=0, le=80)
    packs_per_year: float | None = Field(default=None, ge=0, le=100)
    hormonal_contraceptives: int | None = Field(default=None, ge=0, le=1)
    hormonal_contraceptive_years: float | None = Field(default=None, ge=0, le=50)
    iud: int | None = Field(default=None, ge=0, le=1)
    iud_years: float | None = Field(default=None, ge=0, le=50)
    std_history: int | None = Field(default=None, ge=0, le=1)
    std_count: float | None = Field(default=None, ge=0, le=20)
    hpv_history: int | None = Field(default=None, ge=0, le=1)
    cin_history: int | None = Field(default=None, ge=0, le=1)

    @field_validator("first_intercourse_age")
    @classmethod
    def first_before_age(cls, v, info):
        age = info.data.get("age")
        if v is not None and age is not None and v > age:
            raise ValueError("Age at first intercourse cannot be greater than current age")
        return v


class RiskAssessmentOut(ORM):
    id: int
    patient_id: int
    inputs: dict
    probability: float
    category: str
    result: dict
    model_name: str
    model_version: str
    created_by_id: int | None = None
    created_at: datetime
