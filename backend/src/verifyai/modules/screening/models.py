"""Versioned, write-once document screening records.

Each screening of a document version is a new ``document_screening_runs`` row (``run_no`` 1, 2,
...) with its per-check results; findings are separate rows. Nothing is updated or deleted
(database trigger), so earlier runs always remain available.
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
from verifyai.modules.screening.domain import RunStatus, RunTrigger, ScreeningResult, Severity


def _in(values: type[Any]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def _org() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )


def _case() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True)


class DocumentScreeningRun(UUIDPrimaryKey, Base):
    __tablename__ = "document_screening_runs"
    __table_args__ = (
        UniqueConstraint("version_id", "run_no"),
        CheckConstraint(f"status IN ({_in(RunStatus)})", name="status"),
        CheckConstraint(f"trigger IN ({_in(RunTrigger)})", name="trigger"),
        CheckConstraint(f"overall_result IN ({_in(ScreeningResult)})", name="overall_result"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    case_id: Mapped[uuid.UUID] = _case()
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False, index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_versions.id"), nullable=False
    )
    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    overall_result: Mapped[str] = mapped_column(String(40), nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    # One entry per provider: provider, tool, tool_version, status, result_code, summary, facts,
    # warnings, errors, started_at, completed_at, finding_count.
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class DocumentScreeningFinding(UUIDPrimaryKey, Base):
    __tablename__ = "document_screening_findings"
    __table_args__ = (
        UniqueConstraint("run_id", "position"),
        CheckConstraint(f"severity IN ({_in(Severity)})", name="severity"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    case_id: Mapped[uuid.UUID] = _case()
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_screening_runs.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(String(200), nullable=False)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    region: Mapped[dict[str, float] | None] = mapped_column(JSONB)
    tool: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class DocumentScreeningArtifact(UUIDPrimaryKey, Base):
    """A generated visual (overlay or heatmap). The bytes live encrypted in document storage."""

    __tablename__ = "document_screening_artifacts"
    __table_args__ = (
        UniqueConstraint("run_id", "name"),
        CheckConstraint(
            "kind IN ('REGION_OVERLAY', 'ELA_HEATMAP', 'TEMPLATE_OVERLAY')", name="kind"
        ),
        CheckConstraint("content_type IN ('image/png')", name="content_type"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_screening_runs.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
