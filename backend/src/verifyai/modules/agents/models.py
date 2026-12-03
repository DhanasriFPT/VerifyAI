"""Agent runs, their findings and the evidence behind each finding. All write-once (trigger):
a new run or retry adds rows; earlier ones stay as they were."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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
from verifyai.modules.agents.domain import AgentStatus, AgentType, FindingLabel, RunTrigger
from verifyai.modules.discrepancies.rules import EvidenceSource


def _in(values: Any) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def _fk(target: str) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=False, index=True)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)


class AgentRun(UUIDPrimaryKey, Base):
    __tablename__ = "ai_agent_runs"
    __table_args__ = (
        CheckConstraint(f"agent_type IN ({_in(AgentType)})", name="agent_type"),
        CheckConstraint(f"status IN ({_in(AgentStatus)})", name="status"),
        CheckConstraint(f"trigger IN ({_in(RunTrigger)})", name="trigger"),
        CheckConstraint("(status = 'ERROR') = (error IS NOT NULL)", name="error"),
        CheckConstraint("(trigger = 'AUTO') = (triggered_by IS NULL)", name="started_by"),
        UniqueConstraint("case_id", "analysis_no", "agent_type"),
    )

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id")
    case_id: Mapped[uuid.UUID] = _fk("bgv_cases.id")
    analysis_no: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_type: Mapped[str] = mapped_column(String(24), nullable=False)
    agent_version: Mapped[str] = mapped_column(String(48), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    error: Mapped[str | None] = mapped_column(String(120))
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger: Mapped[str] = mapped_column(String(8), nullable=False)
    # None: started by the system.
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    # Early result: some values it used were not yet checked by a person.
    provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _created()


class AgentFindingRecord(UUIDPrimaryKey, Base):
    __tablename__ = "ai_agent_findings"
    __table_args__ = (
        CheckConstraint(f"label IN ({_in(FindingLabel)})", name="label"),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence"),
        UniqueConstraint("run_id", "position"),
    )

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id")
    case_id: Mapped[uuid.UUID] = _fk("bgv_cases.id")
    run_id: Mapped[uuid.UUID] = _fk("ai_agent_runs.id")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    check_code: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(32), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(64))
    subject_type: Mapped[str | None] = mapped_column(String(16))
    subject_id: Mapped[str | None] = mapped_column(String(64))
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation: Mapped[str | None] = mapped_column(String(64))
    confidence: Mapped[float | None] = mapped_column(Float)
    # The matching comparison finding, which carries the human decisions.
    discrepancy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discrepancies.id")
    )
    created_at: Mapped[datetime] = _created()


class AgentEvidence(UUIDPrimaryKey, Base):
    __tablename__ = "ai_agent_evidence"
    __table_args__ = (
        CheckConstraint(f"source IN ({_in(EvidenceSource)})", name="source"),
        UniqueConstraint("finding_id", "position"),
    )

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id")
    case_id: Mapped[uuid.UUID] = _fk("bgv_cases.id")
    finding_id: Mapped[uuid.UUID] = _fk("ai_agent_findings.id")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    value: Mapped[str | None] = mapped_column(Text)
    # Where the value came from: document, field, page, review status, confidence, ...
    reference: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created()
