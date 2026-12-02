"""Candidate portal API schemas.

Every request model forbids unknown fields, so the API cannot be used to submit anything that is
not listed here - in particular no passwords, OTPs, PINs or portal login details. Validation
errors never echo submitted values (see ``core.errors``).
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from verifyai.modules.cases.domain import CaseStatus, EvidenceArea, EvidenceType

_PHONE = re.compile(r"^\+?[0-9][0-9 ()-]{6,19}$")
_POSTAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 -]{2,9}$")
_UAN = re.compile(r"^\d{12}$")
_TOKEN = r"^[A-Za-z0-9_-]{20,128}$"  # noqa: S105 - a pattern, not a secret
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ./_-]{0,63}$")

PortalStage = Literal[
    "CONSENT",
    "INFORMATION",
    "DOCUMENTS",
    "CLARIFICATION",
    "SUBMITTED",
    "CONSENT_WITHDRAWN",
    "CLOSED",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _clean_text(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split())
    if any(not ch.isprintable() for ch in v):
        raise ValueError("Contains characters that are not allowed")
    return v or None


def _required_text(v: str) -> str:
    cleaned = _clean_text(v)
    if not cleaned:
        raise ValueError("This field is required")
    return cleaned


# --- session ---------------------------------------------------------------------------------


class AcceptInvitationRequest(StrictModel):
    token: str = Field(pattern=_TOKEN)


class InvitationStatusOut(BaseModel):
    """What the candidate start page may show. Never includes ids, hashes or candidate data."""

    state: Literal[
        "VALID", "INVALID", "EXPIRED", "REVOKED", "ALREADY_SUBMITTED", "ALREADY_USED",
        "CASE_NOT_OPEN", "ORGANIZATION_INACTIVE",
    ]  # fmt: skip
    message: str | None = Field(default=None, description="Shown when the link cannot be used.")
    organization_name: str | None = Field(default=None, description="Only for a VALID link.")
    expires_at: datetime | None = Field(default=None, description="Only for a VALID link.")


# --- consent ---------------------------------------------------------------------------------


class NoticeSectionOut(BaseModel):
    heading: str
    body: str


class ConsentNoticeOut(BaseModel):
    version: str
    purpose: str
    purpose_label: str
    title: str
    organization_name: str
    sections: list[NoticeSectionOut]
    acknowledgement: str


class ConsentRequest(StrictModel):
    notice_version: str = Field(min_length=1, max_length=32)
    purpose: str = Field(min_length=1, max_length=64)
    accepted: Literal[True] = Field(description="Explicit affirmative consent; must be true.")


class ConsentOut(BaseModel):
    state: Literal["GIVEN", "WITHDRAWN"]
    notice_version: str
    purpose: str
    given_at: datetime
    withdrawn_at: datetime | None = None


# --- personal information --------------------------------------------------------------------


class ProfileIn(StrictModel):
    full_name: str = Field(max_length=200, description="As it appears on your documents.")
    other_names: str | None = Field(default=None, max_length=200)
    date_of_birth: date
    phone: str = Field(max_length=32)
    address_line1: str = Field(max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    city: str = Field(max_length=120)
    state: str = Field(max_length=120)
    postal_code: str = Field(max_length=16)
    country: str = Field(max_length=80)
    uan: str | None = Field(
        default=None,
        description=(
            "Optional 12-digit Universal Account Number. Write-only: omit to keep the stored "
            "value, send null to remove it. Never send EPFO/UAN passwords or OTPs."
        ),
    )

    _req = field_validator("full_name", "address_line1", "city", "state", "country")(_required_text)
    _opt = field_validator("other_names", "address_line2")(_clean_text)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        if not _PHONE.match(v):
            raise ValueError("Enter a valid phone number")
        return v

    @field_validator("postal_code")
    @classmethod
    def _postal(cls, v: str) -> str:
        if not _POSTAL.match(v):
            raise ValueError("Enter a valid postal code")
        return v.upper()

    @field_validator("uan")
    @classmethod
    def _uan(cls, v: str | None) -> str | None:
        if v is None:
            return None
        compact = re.sub(r"[\s-]", "", v)
        if not _UAN.match(compact):
            raise ValueError("UAN must be 12 digits")
        return compact

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v: date) -> date:
        today = date.today()
        age = today.year - v.year - ((today.month, today.day) < (v.month, v.day))
        if not 16 <= age <= 100:
            raise ValueError("Enter a valid date of birth")
        return v


class ProfileOut(BaseModel):
    full_name: str
    other_names: str | None
    date_of_birth: date
    phone: str
    address_line1: str
    address_line2: str | None
    city: str
    state: str
    postal_code: str
    country: str
    uan_masked: str | None = Field(description="Only the last four digits are shown.")
    updated_at: datetime


# --- employment / education ------------------------------------------------------------------


class EmploymentIn(StrictModel):
    employer_name: str = Field(max_length=200)
    employee_id: str | None = Field(default=None, max_length=64)
    designation: str = Field(max_length=120)
    start_date: date
    end_date: date | None = Field(default=None, description="Leave empty for a current employer.")
    location: str | None = Field(default=None, max_length=120)

    _req = field_validator("employer_name", "designation")(_required_text)
    _opt = field_validator("location")(_clean_text)

    @field_validator("employee_id")
    @classmethod
    def _ref(cls, v: str | None) -> str | None:
        v = _clean_text(v)
        if v is not None and not _REFERENCE.match(v):
            raise ValueError("Use letters, digits and . / _ - only")
        return v

    @model_validator(mode="after")
    def _dates(self) -> EmploymentIn:
        today = date.today()
        if self.start_date > today:
            raise ValueError("Start date cannot be in the future")
        if self.end_date is not None:
            if self.end_date > today:
                raise ValueError("End date cannot be in the future")
            if self.end_date < self.start_date:
                raise ValueError("End date must be on or after the start date")
        if self.start_date.year < 1950:
            raise ValueError("Enter a valid start date")
        return self


class EmploymentOut(BaseModel):
    id: uuid.UUID
    employer_name: str
    employee_id: str | None
    designation: str
    start_date: date
    end_date: date | None
    location: str | None
    version: int


class EducationIn(StrictModel):
    institution: str = Field(max_length=200)
    university: str | None = Field(default=None, max_length=200)
    degree: str = Field(max_length=120)
    specialization: str | None = Field(default=None, max_length=120)
    registration_number: str | None = Field(default=None, max_length=64)
    graduation_year: int

    _req = field_validator("institution", "degree")(_required_text)
    _opt = field_validator("university", "specialization")(_clean_text)

    @field_validator("registration_number")
    @classmethod
    def _ref(cls, v: str | None) -> str | None:
        v = _clean_text(v)
        if v is not None and not _REFERENCE.match(v):
            raise ValueError("Use letters, digits and . / _ - only")
        return v

    @field_validator("graduation_year")
    @classmethod
    def _year(cls, v: int) -> int:
        if not 1950 <= v <= date.today().year + 1:
            raise ValueError("Enter a valid graduation year")
        return v


class EducationOut(BaseModel):
    id: uuid.UUID
    institution: str
    university: str | None
    degree: str
    specialization: str | None
    registration_number: str | None
    graduation_year: int
    version: int


# --- documents -------------------------------------------------------------------------------


class DocumentFields(StrictModel):
    """Non-file form fields accepted with a new document upload."""

    document_type: EvidenceType
    employment_id: uuid.UUID | None = None
    education_id: uuid.UUID | None = None


class DocumentVersionOut(BaseModel):
    id: uuid.UUID
    version_no: int
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    scan_status: str
    scan_engine: str | None = Field(
        default=None,
        description="Scanner that checked the file. dev-signature-scanner/* is a development "
        "stand-in that detects only the EICAR test file - it is not malware protection.",
    )
    scanned_at: datetime | None = None
    uploaded_at: datetime
    uploaded_by_type: str


class DocumentOut(BaseModel):
    id: uuid.UUID
    document_type: EvidenceType
    area: EvidenceArea
    label: str
    employment_id: uuid.UUID | None
    education_id: uuid.UUID | None
    created_at: datetime
    removed_at: datetime | None = None
    current_version: DocumentVersionOut
    versions: list[DocumentVersionOut]


class ChecklistItem(BaseModel):
    document_type: EvidenceType
    area: EvidenceArea
    label: str
    required: bool
    uploaded_count: int


# --- details on file -------------------------------------------------------------------------


class RecordOnFile(BaseModel):
    """What the organisation's HR records hold about the candidate (read-only for them)."""

    full_name: str
    email: str
    phone: str | None
    position: str | None
    department: str | None
    location: str | None
    expected_joining_date: date | None
    source: Literal["HR_SYSTEM", "VERIFYAI"] = Field(
        description="HR_SYSTEM = imported from the organisation's HR system (Zoho People)."
    )
    source_name: str | None


class RecordReviewIn(StrictModel):
    confirmed: bool
    note: str | None = Field(
        default=None, max_length=1000, description="Required when the details are not correct."
    )

    _note = field_validator("note")(_clean_text)

    @model_validator(mode="after")
    def _needs_note(self) -> RecordReviewIn:
        if not self.confirmed and not self.note:
            raise ValueError("Tell us what is wrong so HR can correct it")
        return self


class RecordReviewOut(BaseModel):
    confirmed: bool
    note: str | None
    reviewed_at: datetime


# --- overview ----------------------------------------------------------------------------------


class CandidateOverview(BaseModel):
    case_reference: str
    organization_name: str
    candidate_name: str
    candidate_email: str
    status: CaseStatus
    stage: PortalStage
    can_edit: bool
    consent: ConsentOut | None
    current_notice_version: str
    profile_complete: bool
    employment_count: int
    education_count: int
    requires_employment: bool
    requires_education: bool
    information_completed_at: datetime | None
    submitted_at: datetime | None
    checklist: list[ChecklistItem]
    max_upload_bytes: int
    record_on_file: RecordOnFile | None = None
    record_review: RecordReviewOut | None = None


class CandidateSubmission(BaseModel):
    """Staff view of what the candidate provided (UAN masked)."""

    consent_history: list[ConsentOut]
    profile: ProfileOut | None
    employments: list[EmploymentOut]
    educations: list[EducationOut]
    information_completed_at: datetime | None
    submitted_at: datetime | None
    record_review: RecordReviewOut | None = None
