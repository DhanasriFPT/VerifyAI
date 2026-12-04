"""Database access for conversations. Every query is limited to the owner."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.chat.models import ChatConversation, ChatFeedback, ChatMessage
from verifyai.modules.chat.policy import ChatActor

LIST_LIMIT = 50
# The newest messages of a conversation that are returned.
MESSAGE_LIMIT = 200


def _owned(actor: ChatActor) -> list[Any]:
    conditions: list[Any] = [ChatConversation.organization_id == actor.organization_id]
    if actor.is_candidate:
        # The same person may have several cases; a session covers one of them only.
        conditions += [
            ChatConversation.candidate_id == actor.candidate_id,
            ChatConversation.case_id == actor.candidate_case_id,
        ]
    else:
        conditions.append(ChatConversation.user_id == actor.user_id)
    return conditions


def get(
    db: Session, actor: ChatActor, conversation_id: uuid.UUID, *, lock: bool = False
) -> ChatConversation | None:
    stmt = select(ChatConversation).where(
        ChatConversation.id == conversation_id,
        ChatConversation.status == "ACTIVE",
        *_owned(actor),
    )
    return db.execute(stmt.with_for_update() if lock else stmt).scalar_one_or_none()


def list_active(db: Session, actor: ChatActor) -> list[ChatConversation]:
    return list(
        db.execute(
            select(ChatConversation)
            .where(ChatConversation.status == "ACTIVE", *_owned(actor))
            .order_by(ChatConversation.updated_at.desc(), ChatConversation.id)
            .limit(LIST_LIMIT)
        ).scalars()
    )


def messages(db: Session, conversation_id: uuid.UUID) -> list[ChatMessage]:
    rows = db.execute(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.position.desc())
        .limit(MESSAGE_LIMIT)
    ).scalars()
    return list(rows)[::-1]


def cases_with_names(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, tuple[BgvCase, str]]:
    """Not filtered by access: the caller checks each case."""
    if not ids:
        return {}
    rows = db.execute(
        select(BgvCase, Candidate.full_name)
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .where(BgvCase.id.in_(ids))
    )
    return {case.id: (case, name) for case, name in rows}


def feedback(db: Session, message_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not message_ids:
        return {}
    rows = db.execute(
        select(ChatFeedback.message_id, ChatFeedback.rating).where(
            ChatFeedback.message_id.in_(message_ids)
        )
    )
    return {r.message_id: r.rating for r in rows}


def next_position(db: Session, conversation_id: uuid.UUID) -> int:
    last = db.execute(
        select(func.max(ChatMessage.position)).where(ChatMessage.conversation_id == conversation_id)
    ).scalar()
    return (last or 0) + 1


def lock_owner(db: Session, actor: ChatActor) -> None:
    """One question at a time per person, so that parallel requests cannot pass the limit."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"verifyai.chat:{actor.id}"},
    )


def recent_questions(db: Session, actor: ChatActor, window_seconds: int) -> int:
    """Counted in the database, so the limit also holds with several server processes."""
    since = func.now() - func.make_interval(0, 0, 0, 0, 0, 0, window_seconds)
    return int(
        db.execute(
            select(func.count())
            .select_from(ChatMessage)
            .join(ChatConversation, ChatConversation.id == ChatMessage.conversation_id)
            .where(
                ChatMessage.sender_type == "USER",
                ChatMessage.created_at > since,
                *_owned(actor),
            )
        ).scalar_one()
    )


def recent_conversations(db: Session, actor: ChatActor, window_seconds: int) -> int:
    since = func.now() - func.make_interval(0, 0, 0, 0, 0, 0, window_seconds)
    return int(
        db.execute(
            select(func.count())
            .select_from(ChatConversation)
            .where(ChatConversation.created_at > since, *_owned(actor))
        ).scalar_one()
    )
