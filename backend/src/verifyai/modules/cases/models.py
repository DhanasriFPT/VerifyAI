"""Candidates, preliminary BGV cases, required evidence and candidate invitations."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, Timestamps, UUIDPrimaryKey, Versioned
from verifyai.modules.cases.domain import CaseStatus, EvidenceType, PreliminaryOutcome

_STATUS_VALUES = ", ".join(f"'{s.value}'" for s in CaseStatus)
_OUTCOME_VALUES = ", ".join(f"'{o.value}'" for o in PreliminaryOutcome)
_EVIDENCE_VALUES = ", ".join(f"'{e.value}'" for e in EvidenceType)


class Candidate(UUIDPrimaryKey, Timestamps, Versioned, Base):
    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        UniqueConstraint("organization_id", "email"),
        UniqueConstraint("organization_id", "candidate_code"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    candidate_code: Mapped[str] = mapped_column(String(32), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32))
    position: Mapped[str | None] = mapped_column(String(120))
    department: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(120))
    expected_joining_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class BgvCase(UUIDPrimaryKey, Timestamps, Versioned, Base):
    __tablename__ = "bgv_cases"
    __table_args__ = (
        CheckConstraint(f"status IN ({_STATUS_VALUES})", name="status"),
        # NULL = preliminary review not started. Only the three approved outcomes are storable.
        CheckConstraint(
            f"preliminary_outcome IS NULL OR preliminary_outcome IN ({_OUTCOME_VALUES})",
            name="preliminary_outcome",
        ),
        CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL)", name="cancelled_consistency"
        ),
        UniqueConstraint("organization_id", "case_reference"),
        Index("ix_bgv_cases_organization_id_status", "organization_id", "status"),
        Index("ix_bgv_cases_assigned_analyst_id", "assigned_analyst_id"),
        Index("ix_bgv_cases_assigned_hr_id", "assigned_hr_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False, index=True
    )
    case_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(48), nullable=False, server_default="DRAFT")
    preliminary_outcome: Mapped[str | None] = mapped_column(String(32))
    assigned_analyst_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    assigned_hr_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    due_date: Mapped[date | None] = mapped_column(Date)
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    # Candidate portal milestones (set by candidate actions).
    information_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class VerificationRequirement(UUIDPrimaryKey, Base):
    """Evidence the candidate must provide for a case. Toggled, never deleted."""

    __tablename__ = "verification_requirements"
    __table_args__ = (
        CheckConstraint(f"document_type IN ({_EVIDENCE_VALUES})", name="document_type"),
        UniqueConstraint("case_id", "document_type"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    document_type: Mapped[str] = mapped_column(String(48), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class InvitationStatus(StrEnum):
    """Lifecycle of one invitation link (each send or retry creates a new row and token)."""

    CREATED = "CREATED"
    SEND_PENDING = "SEND_PENDING"
    SENT = "SENT"  # the email adapter confirmed it (see delivery_status for what that means)
    SEND_FAILED = "SEND_FAILED"
    EXPIRED = "EXPIRED"
    ACCEPTED = "ACCEPTED"
    REVOKED = "REVOKED"
    # Manually shared links (no email): usable until the candidate submits, it expires or HR
    # revokes it; USED once the candidate has submitted.
    ACTIVE = "ACTIVE"
    USED = "USED"


# Invitations that may still become (or are) a usable link. At most one per case (unique index).
LIVE_INVITATION_STATUSES = (
    InvitationStatus.CREATED,
    InvitationStatus.SEND_PENDING,
    InvitationStatus.SENT,
    InvitationStatus.ACTIVE,
)


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"
    # A real mail provider accepted the message for delivery (SMTP 250). Not proof of inbox.
    ACCEPTED_BY_PROVIDER = "ACCEPTED_BY_PROVIDER"
    # Development adapter: written to the local dev mailbox. NOT delivered to the candidate.
    CAPTURED_DEV = "CAPTURED_DEV"
    # Reserved for provider delivery webhooks (not available with plain SMTP).
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"  # rows created before delivery tracking existed
    NOT_APPLICABLE = "NOT_APPLICABLE"  # manually shared link: nothing is emailed


class CaseInvitation(UUIDPrimaryKey, Base):
    """Single-use candidate invitation. Only the SHA-256 digest of the token is stored."""

    __tablename__ = "case_invitations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CREATED','SEND_PENDING','SENT','SEND_FAILED','EXPIRED','ACCEPTED',"
            "'REVOKED','ACTIVE','USED')",
            name="status",
        ),
        CheckConstraint(
            "delivery_status IN ('PENDING','ACCEPTED_BY_PROVIDER','CAPTURED_DEV','DELIVERED',"
            "'FAILED','UNKNOWN','NOT_APPLICABLE')",
            name="delivery_status",
        ),
        CheckConstraint(
            "delivery_mode IS NULL OR delivery_mode IN ('DEVELOPMENT','PROVIDER','MANUAL')",
            name="delivery_mode",
        ),
        CheckConstraint(
            "token_ciphertext IS NULL OR status = 'ACTIVE'", name="token_ciphertext_live"
        ),
        Index(
            "uq_case_invitations_live_case",
            "case_id",
            unique=True,
            postgresql_where=text("status IN ('CREATED','SEND_PENDING','SENT','ACTIVE')"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    # Recipient of an emailed link; null for a manually shared link.
    sent_to_email: Mapped[str | None] = mapped_column(String(320))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvitationStatus.CREATED.value
    )
    delivery_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=DeliveryStatus.PENDING.value
    )
    # DEVELOPMENT (local capture) or PROVIDER (real mail server); set once the adapter answers.
    delivery_mode: Mapped[str | None] = mapped_column(String(16))
    provider: Mapped[str | None] = mapped_column(String(32))
    provider_message_id: Mapped[str | None] = mapped_column(String(256))
    # Internal technical failure code (exception class). Never shown to users; no secrets.
    failure_code: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(32))
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # Manual links can be reopened until the case is submitted; email links are single-use.
    reusable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # AES-GCM copy of an ACTIVE manual link's token so HR can copy it again. Never used for
    # lookup (that is ``token_hash``) and erased when the link closes.
    token_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
