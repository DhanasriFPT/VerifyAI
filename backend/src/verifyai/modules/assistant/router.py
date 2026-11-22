from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.assistant import service as svc
from verifyai.modules.assistant.schemas import AskRequest, AssistantAnswer
from verifyai.modules.identity.deps import client_ip, current_principal
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/cases/{case_id}/assistant", tags=["assistant"])

# Only authentication happens here; the service then checks organisation, role and case
# permission in that order and audits every refusal.
_use = current_principal


@router.post("/ask", response_model=AssistantAnswer)
def ask(
    case_id: uuid.UUID, body: AskRequest, request: Request,
    actor: Principal = Depends(_use), db: Session = Depends(get_db),
) -> AssistantAnswer:  # fmt: skip
    """Answer a question about one case from that case's evidence only. Every claim cites
    evidence; hiring recommendations are refused."""
    state = request.app.state
    return svc.ask(
        db, actor, case_id, body, client_ip(request), state.ai_gateway, state.assistant_limiter
    )


@router.get("/history", response_model=list[AssistantAnswer])
def history(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_use), db: Session = Depends(get_db),
) -> list[AssistantAnswer]:  # fmt: skip
    return svc.history(db, actor, case_id, client_ip(request))
