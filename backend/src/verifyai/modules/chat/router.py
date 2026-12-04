"""Staff chat API. The candidate portal has its own router (candidate_router)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import NotFoundError, TooManyRequestsError
from verifyai.db.session import commit_before_response, get_db
from verifyai.modules.chat import service as svc
from verifyai.modules.chat.policy import ChatActor, staff_actor
from verifyai.modules.chat.safety import SafeRoute
from verifyai.modules.chat.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    FeedbackIn,
    MessageCreate,
    MessageResult,
    SuggestionsOut,
)
from verifyai.modules.identity.deps import client_ip, get_settings_dep, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

# Saved before the answer is sent, so a person never sees an answer that was not stored.
COMMIT_FIRST = [Depends(commit_before_response, scope="function")]


def chat_enabled(settings: Settings = Depends(get_settings_dep)) -> None:
    if not settings.chat_enabled:
        raise NotFoundError("The assistant is not available")


def ip_limit(request: Request) -> None:
    if not request.app.state.chat_ip_limiter.hit(client_ip(request) or "unknown"):
        raise TooManyRequestsError("Too many requests. Wait a few minutes and try again.")


router = APIRouter(
    prefix="/chat", tags=["chat"], route_class=SafeRoute,
    dependencies=[*COMMIT_FIRST, Depends(chat_enabled)],
)  # fmt: skip


def _staff(principal: Principal = Depends(require_permission(Permission.CHAT_ACCESS))) -> ChatActor:
    return staff_actor(principal)


_actor = Depends(_staff)
_db = Depends(get_db)
_settings = Depends(get_settings_dep)
_limited = [Depends(ip_limit)]


@router.get("/suggestions", response_model=SuggestionsOut)
def get_suggestions(
    case_id: uuid.UUID | None = Query(default=None),
    actor: ChatActor = _actor, db: Session = _db, settings: Settings = _settings,
) -> SuggestionsOut:  # fmt: skip
    """Suggested questions, and the case context if the caller may ask about that case."""
    return svc.suggest(db, actor, case_id, settings)


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(actor: ChatActor = _actor, db: Session = _db) -> list[ConversationOut]:
    return svc.list_conversations(db, actor)


@router.post(
    "/conversations", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED,
    dependencies=_limited,
)  # fmt: skip
def create_conversation(
    body: ConversationCreate, request: Request, actor: ChatActor = _actor, db: Session = _db,
    settings: Settings = _settings,
) -> ConversationDetail:  # fmt: skip
    return svc.create(db, actor, body.case_id, client_ip(request), settings)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID, request: Request, actor: ChatActor = _actor, db: Session = _db
) -> ConversationDetail:
    return svc.detail(db, actor, conversation_id, client_ip(request))


@router.patch("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_conversation(
    conversation_id: uuid.UUID, body: ConversationUpdate, request: Request,
    actor: ChatActor = _actor, db: Session = _db,
) -> Response:  # fmt: skip
    svc.archive(db, actor, conversation_id, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/conversations/{conversation_id}/messages", response_model=MessageResult,
    dependencies=_limited,
)  # fmt: skip
def send_message(
    conversation_id: uuid.UUID, body: MessageCreate, request: Request,
    actor: ChatActor = _actor, db: Session = _db, settings: Settings = _settings,
) -> MessageResult:  # fmt: skip
    return svc.send(
        db, actor, conversation_id, body.content, client_ip(request), settings,
        request.app.state.chat_gateway,
    )  # fmt: skip


@router.post(
    "/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_limited,
)  # fmt: skip
def give_feedback(
    message_id: uuid.UUID, body: FeedbackIn, request: Request,
    actor: ChatActor = _actor, db: Session = _db,
) -> Response:  # fmt: skip
    svc.give_feedback(db, actor, message_id, body, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
