"""VerifyAI Assistant storage. Messages, citations and feedback are write-once (trigger)."""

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


def _fk(target: str, *, index: bool = False) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=False, index=index)


def _optional_fk(target: str, *, index: bool = False) -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=True, index=index)


def _now(*, index: bool = False) -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False, index=index
    )


class ChatConversation(UUIDPrimaryKey, Base):
    """Owned by one staff user or by one candidate (who always has a case)."""

    __tablename__ = "chat_conversations"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name="status"),
        CheckConstraint("(user_id IS NULL) <> (candidate_id IS NULL)", name="one_owner"),
        CheckConstraint("candidate_id IS NULL OR case_id IS NOT NULL", name="candidate_case"),
        CheckConstraint("(status = 'ARCHIVED') = (archived_at IS NOT NULL)", name="archived"),
    )

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id", index=True)
    user_id: Mapped[uuid.UUID | None] = _optional_fk("users.id", index=True)
    candidate_id: Mapped[uuid.UUID | None] = _optional_fk("candidates.id", index=True)
    case_id: Mapped[uuid.UUID | None] = _optional_fk("bgv_cases.id", index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatMessage(UUIDPrimaryKey, Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("sender_type IN ('USER', 'ASSISTANT')", name="sender_type"),
        CheckConstraint(
            "message_type IN ('QUESTION', 'ANSWER', 'HELP', 'REFUSAL', 'NO_EVIDENCE')",
            name="message_type",
        ),
        CheckConstraint("char_length(content) BETWEEN 1 AND 4000", name="content_length"),
        UniqueConstraint("conversation_id", "position"),
    )

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id", index=True)
    conversation_id: Mapped[uuid.UUID] = _fk("chat_conversations.id")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    sender_type: Mapped[str] = mapped_column(String(16), nullable=False)
    message_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Identifiers, phone numbers and email addresses are masked before storage.
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_content: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    intent: Mapped[str | None] = mapped_column(String(32))
    model_name: Mapped[str | None] = mapped_column(String(128))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    request_id: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    token_usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _now(index=True)


class ChatCitation(UUIDPrimaryKey, Base):
    __tablename__ = "chat_citations"
    __table_args__ = (UniqueConstraint("message_id", "position"),)

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id", index=True)
    message_id: Mapped[uuid.UUID] = _fk("chat_messages.id")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    display_label: Mapped[str] = mapped_column(String(200), nullable=False)
    section_reference: Mapped[str | None] = mapped_column(String(120))
    details: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB(none_as_null=True))
    created_at: Mapped[datetime] = _now()


class ChatFeedback(UUIDPrimaryKey, Base):
    __tablename__ = "chat_feedback"
    __table_args__ = (
        CheckConstraint("rating IN ('UP', 'DOWN')", name="rating"),
        CheckConstraint("(user_id IS NULL) <> (candidate_id IS NULL)", name="one_owner"),
        UniqueConstraint("message_id"),
    )

    organization_id: Mapped[uuid.UUID] = _fk("organizations.id", index=True)
    message_id: Mapped[uuid.UUID] = _fk("chat_messages.id")
    user_id: Mapped[uuid.UUID | None] = _optional_fk("users.id")
    candidate_id: Mapped[uuid.UUID | None] = _optional_fk("candidates.id")
    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(48))
    comment: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = _now()
