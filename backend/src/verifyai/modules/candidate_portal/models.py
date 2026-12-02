"""Candidate portal tables: candidate sessions, consent records and candidate-provided information.

All rows are tenant-scoped (RLS) and additionally scoped to one BGV case. Candidate-provided
information is never deleted: list entries are soft-removed (``removed_at``) before submission.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, Timestamps, UUIDPrimaryKey, Versioned


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )


def _case_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True)


class CandidateSession(UUIDPrimaryKey, Base):
    """Server-side candidate session for one case. Only token digests are stored."""

    __tablename__ = "candidate_sessions"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    case_id: Mapped[uuid.UUID] = _case_fk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    invitation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_invitations.id"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    csrf_token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(32))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(256))


class ConsentRecord(UUIDPrimaryKey, Base):
    """One consent grant. Withdrawal sets ``withdrawn_at``; rows are never deleted or rewritten
    (enforced by a database trigger). At most one active (GIVEN) record per case."""

    __tablename__ = "consent_records"
    __table_args__ = (
        CheckConstraint("state IN ('GIVEN','WITHDRAWN')", name="state"),
        CheckConstraint(
            "(state = 'WITHDRAWN') = (withdrawn_at IS NOT NULL)", name="withdrawn_consistency"
        ),
        Index(
            "uq_consent_records_active_case",
            "case_id",
            unique=True,
            postgresql_where=text("state = 'GIVEN'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = _org_fk()
    case_id: Mapped[uuid.UUID] = _case_fk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    notice_version: Mapped[str] = mapped_column(String(32), nullable=False)
    notice_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(256))


class CandidateProfile(UUIDPrimaryKey, Timestamps, Versioned, Base):
    """Personal information as provided by the candidate for one case."""

    __tablename__ = "candidate_profiles"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, unique=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    other_names: Mapped[str | None] = mapped_column(String(200))
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    address_line1: Mapped[str] = mapped_column(String(200), nullable=False)
    address_line2: Mapped[str | None] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(120), nullable=False)
    postal_code: Mapped[str] = mapped_column(String(16), nullable=False)
    country: Mapped[str] = mapped_column(String(80), nullable=False)
    # Universal Account Number (12 digits). Never logged; returned to clients masked only.
    uan: Mapped[str | None] = mapped_column(String(12))


class CandidateEmployment(UUIDPrimaryKey, Timestamps, Versioned, Base):
    __tablename__ = "candidate_employments"
    __table_args__ = (
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="date_order"),
    )

    organization_id: Mapped[uuid.UUID] = _org_fk()
    case_id: Mapped[uuid.UUID] = _case_fk()
    employer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    employee_id: Mapped[str | None] = mapped_column(String(64))
    designation: Mapped[str] = mapped_column(String(120), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)  # NULL = current employer
    location: Mapped[str | None] = mapped_column(String(120))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CandidateEducation(UUIDPrimaryKey, Timestamps, Versioned, Base):
    __tablename__ = "candidate_educations"
    __table_args__ = (
        CheckConstraint("graduation_year BETWEEN 1950 AND 2100", name="graduation_year"),
    )

    organization_id: Mapped[uuid.UUID] = _org_fk()
    case_id: Mapped[uuid.UUID] = _case_fk()
    institution: Mapped[str] = mapped_column(String(200), nullable=False)
    university: Mapped[str | None] = mapped_column(String(200))
    degree: Mapped[str] = mapped_column(String(120), nullable=False)
    specialization: Mapped[str | None] = mapped_column(String(120))
    registration_number: Mapped[str | None] = mapped_column(String(64))
    graduation_year: Mapped[int] = mapped_column(Integer, nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CandidateRecordReview(UUIDPrimaryKey, Base):
    """The candidate's answer about the details HR holds (append-only; the latest counts)."""

    __tablename__ = "candidate_record_reviews"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    case_id: Mapped[uuid.UUID] = _case_fk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
