"""Candidate chat API: candidate sessions only, and only the session's own case."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.db.session import get_db
from verifyai.modules.candidate_portal.auth import CandidatePrincipal
from verifyai.modules.candidate_portal.deps import current_candidate
from verifyai.modules.chat import service as svc
from verifyai.modules.chat.policy import ChatActor, candidate_actor
from verifyai.modules.chat.router import COMMIT_FIRST, chat_enabled, ip_limit
from verifyai.modules.chat.safety import SafeRoute
from verifyai.modules.chat.schemas import (
    CandidateConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    FeedbackIn,
    MessageCreate,
    MessageResult,
    SuggestionsOut,
)
from verifyai.modules.identity.deps import client_ip, get_settings_dep

router = APIRouter(
    prefix="/candidate/chat", tags=["candidate-chat"], route_class=SafeRoute,
    dependencies=[*COMMIT_FIRST, Depends(chat_enabled)],
)  # fmt: skip


def _candidate(principal: CandidatePrincipal = Depends(current_candidate)) -> ChatActor:
    return candidate_actor(principal)


_actor = Depends(_candidate)
_db = Depends(get_db)
_settings = Depends(get_settings_dep)
_limited = [Depends(ip_limit)]


@router.get("/suggestions", response_model=SuggestionsOut)
def get_suggestions(
    actor: ChatActor = _actor, db: Session = _db, settings: Settings = _settings
) -> SuggestionsOut:
    return svc.suggest(db, actor, None, settings)


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(actor: ChatActor = _actor, db: Session = _db) -> list[ConversationOut]:
    return svc.list_conversations(db, actor)


@router.post(
    "/conversations", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED,
    dependencies=_limited,
)  # fmt: skip
def create_conversation(
    body: CandidateConversationCreate, request: Request, actor: ChatActor = _actor,
    db: Session = _db, settings: Settings = _settings,
) -> ConversationDetail:  # fmt: skip
    return svc.create(db, actor, None, client_ip(request), settings)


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
