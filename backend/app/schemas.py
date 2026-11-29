"""Pydantic v2 request/response schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Generic, Optional, TypeVar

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
    last_login_at: Optional[datetime] = None


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=256)
    password: str
    role: Role = Role.VIEWER

    _pw = field_validator("password")(classmethod(lambda cls, v: _check_password(v)))


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=256)
    role: Optional[Role] = None
    is_active: Optional[bool] = None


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
    date_of_birth: Optional[date] = None
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    address: Optional[str] = None
    hpv_status: Optional[str] = Field(default=None, pattern="^(positive|negative|unknown)$")
    clinical_notes: Optional[str] = None

    @field_validator("date_of_birth")
    @classmethod
    def dob_not_future(cls, v):
        if v and v > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return v


class PatientCreate(PatientBase):
    patient_code: Optional[str] = Field(default=None, max_length=64, description="Auto-generated if omitted")


class PatientUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=256)
    date_of_birth: Optional[date] = None
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    address: Optional[str] = None
    hpv_status: Optional[str] = Field(default=None, pattern="^(positive|negative|unknown)$")
    clinical_notes: Optional[str] = None


class PatientOut(PatientBase, ORM):
    id: int
    patient_code: str
    created_at: datetime
    updated_at: datetime


class SpecimenIn(BaseModel):
    specimen_type: str = Field(default="pap_smear", max_length=64)
    collection_date: Optional[date] = None
    collected_by: Optional[str] = Field(default=None, max_length=256)
    notes: Optional[str] = None


class SpecimenOut(SpecimenIn, ORM):
    id: int
    patient_id: int
    created_at: datetime


# ---------------- Analyses ----------------
class AnalysisCreate(BaseModel):
    patient_id: int
    specimen: Optional[SpecimenIn] = None
    specimen_id: Optional[int] = None


class ImageOut(ORM):
    id: int
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    width: int
    height: int
    quality: Optional[dict] = None
    created_at: datetime


class ReviewIn(BaseModel):
    decision: ReviewOutcome
    corrected_label: Optional[FindingLabel] = None
    comments: Optional[str] = Field(default=None, max_length=4000)


class ReviewOut(ORM):
    id: int
    decision: ReviewOutcome
    corrected_label: Optional[FindingLabel] = None
    comments: Optional[str] = None
    reviewer_id: int
    reviewer_name: Optional[str] = None
    created_at: datetime


class AnalysisSummary(ORM):
    id: int
    patient_id: int
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    status: AnalysisStatus
    overall_label: Optional[FindingLabel] = None
    overall_confidence: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class AnalysisOut(AnalysisSummary):
    specimen: Optional[SpecimenOut] = None
    images: list[ImageOut] = []
    reviews: list[ReviewOut] = []
    error_message: Optional[str] = None


class PatientDetail(PatientOut):
    specimens: list[SpecimenOut] = []
    analyses: list[AnalysisSummary] = []


class UploadOut(BaseModel):
    image: ImageOut
    warnings: list[str]
    status: AnalysisStatus


class AuditOut(ORM):
    id: int
    user_id: Optional[int] = None
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    details: Optional[dict] = None
    created_at: datetime


class DashboardStats(BaseModel):
    total_patients: int
    total_analyses: int
    analyses_by_status: dict[str, int]
    findings_by_label: dict[str, int]
    awaiting_review: int
    recent_analyses: list[AnalysisSummary]


class ReportOut(ORM):
    id: int
    analysis_id: int
    report_code: str
    status: str
    created_at: datetime
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    overall_label: Optional[FindingLabel] = None
