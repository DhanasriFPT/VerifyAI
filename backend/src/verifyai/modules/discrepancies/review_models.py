"""Milestone 6 tables: AI explanations, clarifications, resolutions and preliminary reports.

Every table is write-once (database trigger). History is kept by inserting new rows: a new
resolution supersedes the previous one, a regenerated report is a new version, an approval is
its own row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, UUIDPrimaryKey
from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.discrepancies.review_domain import NoteKind, ResolutionType

EXPLANATION_SCOPES = ("DISCREPANCY", "SECTION")
EXPLANATION_SOURCES = ("AI", "TEMPLATE")


def _in(values: Any) -> str:
    return ", ".join(f"'{getattr(v, 'value', v)}'" for v in values)


def _org_col() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )


def _case_col() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True)


def _user_col() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)


class DiscrepancyExplanation(UUIDPrimaryKey, Base):
    """Neutral prose for already-detected discrepancies. ``source`` says whether the AI wrote it
    or the deterministic template was used (AI unavailable, or its output was refused)."""

    __tablename__ = "discrepancy_explanations"
    __table_args__ = (
        CheckConstraint(f"scope IN ({_in(EXPLANATION_SCOPES)})", name="scope"),
        CheckConstraint(f"source IN ({_in(EXPLANATION_SOURCES)})", name="source"),
        CheckConstraint(
            "(scope = 'DISCREPANCY') = (discrepancy_id IS NOT NULL)", name="scope_target"
        ),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("comparison_runs.id"), nullable=False, index=True
    )
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    discrepancy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discrepancies.id")
    )
    section_key: Mapped[str | None] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    fallback_reason: Mapped[str | None] = mapped_column(String(64))
    generated_by: Mapped[uuid.UUID] = _user_col()
    created_at: Mapped[datetime] = _created()


class ClarificationRequest(UUIDPrimaryKey, Base):
    __tablename__ = "clarification_requests"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(discrepancy_ids) = 'array' AND jsonb_array_length(discrepancy_ids) >= 1",
            name="discrepancies_required",
        ),
        CheckConstraint("char_length(message) BETWEEN 10 AND 2000", name="message_length"),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("comparison_runs.id"), nullable=False
    )
    discrepancy_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_invitations.id")
    )
    requested_by: Mapped[uuid.UUID] = _user_col()
    created_at: Mapped[datetime] = _created()


class ClarificationResponse(UUIDPrimaryKey, Base):
    __tablename__ = "clarification_responses"
    __table_args__ = (
        UniqueConstraint("request_id"),
        CheckConstraint("char_length(response_text) BETWEEN 1 AND 4000", name="response_length"),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clarification_requests.id"), nullable=False
    )
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    created_at: Mapped[datetime] = _created()


class ClarificationAttachment(UUIDPrimaryKey, Base):
    """Additional evidence uploaded by the candidate in answer to a clarification request."""

    __tablename__ = "clarification_attachments"
    __table_args__ = (UniqueConstraint("document_id"),)

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clarification_requests.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False
    )
    created_at: Mapped[datetime] = _created()


class DiscrepancyResolution(UUIDPrimaryKey, Base):
    """One human decision on a discrepancy. The highest ``version_no`` is current; earlier rows are
    the version history (``supersedes_id`` links them)."""

    __tablename__ = "discrepancy_resolutions"
    __table_args__ = (
        CheckConstraint(f"resolution IN ({_in(ResolutionType)})", name="resolution"),
        CheckConstraint("char_length(note) BETWEEN 10 AND 2000", name="note_length"),
        UniqueConstraint("discrepancy_id", "version_no"),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    discrepancy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discrepancies.id"), nullable=False, index=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discrepancy_resolutions.id")
    )
    resolution: Mapped[str] = mapped_column(String(48), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    resolved_by: Mapped[uuid.UUID] = _user_col()
    created_at: Mapped[datetime] = _created()


class DiscrepancyReviewNote(UUIDPrimaryKey, Base):
    """An analyst comment or escalation on a discrepancy (append-only; never shown to the
    candidate). An escalation is pending while no decision was recorded after it:
    ``resolution_version`` is the number of decisions that existed when it was raised."""

    __tablename__ = "discrepancy_review_notes"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(NoteKind)})", name="kind"),
        CheckConstraint("char_length(note) BETWEEN 10 AND 2000", name="note_length"),
        CheckConstraint("resolution_version >= 0", name="resolution_version"),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    discrepancy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discrepancies.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[uuid.UUID] = _user_col()
    created_at: Mapped[datetime] = _created()


class PreliminaryReport(UUIDPrimaryKey, Base):
    """A generated report version (a draft until a ``ReportApproval`` row exists for it)."""

    __tablename__ = "preliminary_reports"
    __table_args__ = (
        CheckConstraint(f"outcome IN ({_in(PreliminaryOutcome)})", name="outcome"),
        CheckConstraint("content ? 'disclaimer'", name="disclaimer_present"),
        UniqueConstraint("case_id", "version_no"),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("comparison_runs.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # None: drafted by the system.
    generated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    created_at: Mapped[datetime] = _created()


class ReportApproval(UUIDPrimaryKey, Base):
    __tablename__ = "report_approvals"
    __table_args__ = (
        UniqueConstraint("report_id"),
        CheckConstraint(f"outcome IN ({_in(PreliminaryOutcome)})", name="outcome"),
    )

    organization_id: Mapped[uuid.UUID] = _org_col()
    case_id: Mapped[uuid.UUID] = _case_col()
    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("preliminary_reports.id"), nullable=False
    )
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[uuid.UUID] = _user_col()
    created_at: Mapped[datetime] = _created()
