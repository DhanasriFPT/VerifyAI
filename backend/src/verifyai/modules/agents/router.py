"""Staff API for the AI agents of a case."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from verifyai.db.session import commit_before_response, get_db
from verifyai.modules.agents import service as svc
from verifyai.modules.agents.domain import AgentType
from verifyai.modules.agents.history import AgentHistory
from verifyai.modules.agents.schemas import AgentAnalysis
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(
    prefix="/cases/{case_id}/agents",
    tags=["ai-agents"],
    dependencies=[Depends(commit_before_response, scope="function")],
)

_read = require_permission(Permission.DISCREPANCIES_READ)
_act = require_permission(Permission.REVIEWS_MANAGE)


def _auto(request: Request) -> bool:
    return bool(request.app.state.settings.auto_ai_analysis)


@router.get("", response_model=AgentAnalysis)
def get_analysis(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_read), db: Session = Depends(get_db),
) -> AgentAnalysis:  # fmt: skip
    return svc.analysis(
        db, actor, case_id, request.app.state.agent_registry, client_ip(request), _auto(request)
    )


@router.get("/history", response_model=AgentHistory)
def get_history(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_read), db: Session = Depends(get_db),
) -> AgentHistory:  # fmt: skip
    """Every agent run, and what people decided about the agents' findings."""
    return svc.case_history(db, actor, case_id, client_ip(request))


@router.post("/run", response_model=AgentAnalysis)
def run_analysis(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> AgentAnalysis:  # fmt: skip
    return svc.run_analysis(
        db, actor, case_id, request.app.state.agent_registry, client_ip(request), _auto(request)
    )


@router.post("/{agent}/retry", response_model=AgentAnalysis)
def retry_agent(
    case_id: uuid.UUID, agent: AgentType, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> AgentAnalysis:  # fmt: skip
    return svc.retry(
        db, actor, case_id, agent, request.app.state.agent_registry, client_ip(request),
        _auto(request),
    )
