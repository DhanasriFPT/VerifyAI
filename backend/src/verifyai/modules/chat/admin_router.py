"""Health and usage of the assistant (administrators). Counts only: no names, no texts, no cases."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.db.session import get_db
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.chat.intents import ChatIntent
from verifyai.modules.chat.models import ChatConversation, ChatFeedback, ChatMessage
from verifyai.modules.chat.router import ip_limit
from verifyai.modules.chat.safety import SafeRoute
from verifyai.modules.identity.deps import get_settings_dep, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.knowledge.models import KnowledgeDocument, KnowledgeStatus

router = APIRouter(
    prefix="/chat", tags=["chat"], dependencies=[Depends(ip_limit)], route_class=SafeRoute
)
_manage = Depends(require_permission(Permission.CHAT_MANAGE))
_db = Depends(get_db)

State = Literal["ok", "off", "unavailable", "empty", "not_used"]


class ChatHealth(BaseModel):
    application: State
    database: State
    ai_provider: State
    ai_model: str | None
    embedding_provider: State = Field(description="Text search needs no embeddings.")
    vector_retrieval: State
    knowledge_index: State
    approved_guides: int
    max_messages: int
    window_seconds: int
    message_max_chars: int


class ChatMetrics(BaseModel):
    days: int
    conversations: int
    questions: int
    answered: int
    refused: int
    insufficient_evidence: int
    failed: int = Field(description="Questions that were stored without an answer.")
    average_latency_ms: int | None
    guide_questions: int
    guide_answers: int
    access_denied: int
    provider_errors: int
    feedback_up: int
    feedback_down: int


@router.get("/health", response_model=ChatHealth)
def health(
    request: Request, actor: Principal = _manage, db: Session = _db,
    settings: Settings = Depends(get_settings_dep),
) -> ChatHealth:  # fmt: skip
    guides = db.execute(
        select(func.count())
        .select_from(KnowledgeDocument)
        .where(
            KnowledgeDocument.organization_id == actor.organization_id,
            KnowledgeDocument.status == KnowledgeStatus.APPROVED.value,
        )
    ).scalar_one()
    db.commit()  # the model may be slow to answer: hold no connection meanwhile
    gateway = request.app.state.chat_gateway
    ai: State = "off"
    if gateway is not None:
        ai = "ok" if gateway.provider.health_check() else "unavailable"
    return ChatHealth(
        application="ok" if settings.chat_enabled else "off", database="ok", ai_provider=ai,
        ai_model=gateway.provider.model_id if gateway is not None else None,
        embedding_provider="not_used", vector_retrieval="not_used",
        knowledge_index="ok" if guides else "empty", approved_guides=guides,
        max_messages=settings.chat_max_messages, window_seconds=settings.chat_window_seconds,
        message_max_chars=settings.chat_message_max_chars,
    )  # fmt: skip


@router.get("/metrics", response_model=ChatMetrics)
def metrics(
    days: int = Query(default=30, ge=1, le=365),
    actor: Principal = _manage, db: Session = _db,
) -> ChatMetrics:  # fmt: skip
    since = datetime.now(UTC) - timedelta(days=days)
    org = actor.organization_id
    m = ChatMessage
    ours = (m.organization_id == org, m.created_at > since)
    is_answer = m.sender_type == "ASSISTANT"
    is_guide = m.intent == ChatIntent.KNOWLEDGE_QUESTION.value
    row = db.execute(
        select(
            func.count().filter(m.sender_type == "USER"),
            func.count().filter(is_answer),
            func.count().filter(is_answer, m.message_type.in_(("ANSWER", "HELP"))),
            func.count().filter(is_answer, m.message_type == "REFUSAL"),
            func.count().filter(is_answer, m.message_type == "NO_EVIDENCE"),
            func.avg(m.latency_ms).filter(is_answer),
            func.count().filter(is_answer, is_guide),
            func.count().filter(is_answer, is_guide, m.message_type == "ANSWER"),
            func.count().filter(m.error_code.is_not(None)),
        ).where(*ours)
    ).one()
    questions, answers, answered, refused, insufficient, latency, guide_q, guide_a, errors = row
    conversations = db.execute(
        select(func.count())
        .select_from(ChatConversation)
        .where(ChatConversation.organization_id == org, ChatConversation.created_at > since)
    ).scalar_one()
    denied = db.execute(
        select(func.count())
        .select_from(AuditLog)
        .where(
            AuditLog.organization_id == org, AuditLog.occurred_at > since,
            AuditLog.action == "authz.permission_denied",
            AuditLog.details["attempted"].astext == "chat",
        )
    ).scalar_one()  # fmt: skip
    votes: dict[str, int] = {
        r.rating: r.n
        for r in db.execute(
            select(ChatFeedback.rating, func.count().label("n"))
            .where(ChatFeedback.organization_id == org, ChatFeedback.created_at > since)
            .group_by(ChatFeedback.rating)
        )
    }
    return ChatMetrics(
        days=days, conversations=conversations, questions=questions, answered=answered,
        refused=refused, insufficient_evidence=insufficient, failed=max(0, questions - answers),
        average_latency_ms=round(latency) if latency is not None else None,
        guide_questions=guide_q, guide_answers=guide_a, access_denied=denied,
        provider_errors=errors, feedback_up=votes.get("UP", 0), feedback_down=votes.get("DOWN", 0),
    )  # fmt: skip
