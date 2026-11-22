"""Assistant interactions: the question, the grounded answer and its citations (write-once)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, UUIDPrimaryKey

STATUSES = ("ANSWERED", "NO_EVIDENCE", "REFUSED")


class AssistantInteraction(UUIDPrimaryKey, Base):
    __tablename__ = "assistant_interactions"
    __table_args__ = (
        CheckConstraint("status IN (" + ", ".join(f"'{s}'" for s in STATUSES) + ")", name="status"),
        CheckConstraint("char_length(question) BETWEEN 3 AND 500", name="question_length"),
        # An answered question always cites evidence.
        CheckConstraint(
            "status <> 'ANSWERED' OR jsonb_array_length(cited_ids) >= 1", name="answer_cites"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    retrieved_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    cited_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    dropped_claims: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    fallback_reason: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
