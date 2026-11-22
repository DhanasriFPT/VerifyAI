from __future__ import annotations

import re
import uuid
from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome

_PHONE_ALLOWED = re.compile(r"^\+?[0-9][0-9 \-]{5,22}$")


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class CandidateCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    position: str = Field(min_length=1, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=120)
    expected_joining_date: date | None = None

    @field_validator("full_name", "position", "department", "location", mode="before")
    @classmethod
    def _normalise_text(cls, v: object) -> object:
        return _clean(v) if isinstance(v, str) else v

    @field_validator("full_name", "position")
    @classmethod
    def _required(cls, v: str | None) -> str:
        if not v:
            raise ValueError("This field is required")
        return v

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        v = v.strip()
        if not v:
            return None
        digits = re.sub(r"\D", "", v)
        if not _PHONE_ALLOWED.match(v) or not 7 <= len(digits) <= 15:
            raise ValueError("Enter a valid phone number (7-15 digits, optional leading +)")
        return v

    @field_validator("expected_joining_date")
    @classmethod
    def _joining(cls, v: date | None) -> date | None:
        if v is not None and not date(2000, 1, 1) <= v <= date(2100, 12, 31):
            raise ValueError("Enter a realistic joining date")
        return v


class CandidateOut(BaseModel):
    id: uuid.UUID
    candidate_code: str
    full_name: str
    email: str
    phone: str | None
    position: str | None
    department: str | None
    location: str | None
    expected_joining_date: date | None
    created_at: datetime


class CandidateListItem(BaseModel):
    id: uuid.UUID
    candidate_code: str
    full_name: str
    email: str
    position: str | None
    department: str | None
    location: str | None
    case_count: int
    latest_case_status: CaseStatus | None
    created_at: datetime


class CandidatePage(BaseModel):
    items: list[CandidateListItem]
    next_cursor: str | None


class CandidateCaseSummary(BaseModel):
    id: uuid.UUID
    case_reference: str
    status: CaseStatus
    preliminary_outcome: PreliminaryOutcome | None
    due_date: date | None
    created_at: datetime


class CandidateDetail(CandidateOut):
    cases: list[CandidateCaseSummary]
    can_manage: bool
