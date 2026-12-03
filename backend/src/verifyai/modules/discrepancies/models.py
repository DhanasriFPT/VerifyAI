"""Preliminary comparison tables.

* ``comparison_runs``: one deterministic run of the comparison rules for a case, with the
  evidence matrix snapshot, the ruleset version, a digest of the inputs and the outcome.
* ``discrepancies``: the findings of one run. Every row references at least one piece of
  evidence (database CHECK).

Both are write-once (database trigger): a new run is a new row; earlier runs stay as they were.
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
from verifyai.modules.discrepancies.rules import DiscrepancyCode, Impact, SubjectType


def _in(values: Any) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


RUN_TRIGGERS = ("EXTRACTION_REVIEW_COMPLETED", "RERUN", "AUTOMATIC")


class ComparisonRun(UUIDPrimaryKey, Base):
    __tablename__ = "comparison_runs"
    __table_args__ = (
        CheckConstraint(f"outcome IN ({_in(PreliminaryOutcome)})", name="outcome"),
        CheckConstraint(
            "trigger IN (" + ", ".join(f"'{t}'" for t in RUN_TRIGGERS) + ")", name="trigger"
        ),
        UniqueConstraint("case_id", "run_no"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    ruleset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    matrix: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    # None: started by the system.
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class Discrepancy(UUIDPrimaryKey, Base):
    __tablename__ = "discrepancies"
    __table_args__ = (
        CheckConstraint(f"code IN ({_in(DiscrepancyCode)})", name="code"),
        CheckConstraint(f"impact IN ({_in(Impact)})", name="impact"),
        CheckConstraint(f"subject_type IN ({_in(SubjectType)})", name="subject_type"),
        CheckConstraint(
            "jsonb_typeof(evidence) = 'array' AND jsonb_array_length(evidence) >= 1",
            name="evidence_required",
        ),
        CheckConstraint(
            "severity IS NULL OR severity IN ('INFORMATIONAL', 'LOW', 'MEDIUM', 'HIGH')",
            name="severity",
        ),
        UniqueConstraint("run_id", "position"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("comparison_runs.id"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    impact: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[str | None] = mapped_column(String(64))
    field_name: Mapped[str | None] = mapped_column(String(64))
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    # Deterministic assessment (enrichment.py); NULL for runs made before it existed.
    severity: Mapped[str | None] = mapped_column(String(16))
    recommended_action: Mapped[str | None] = mapped_column(String(40))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
