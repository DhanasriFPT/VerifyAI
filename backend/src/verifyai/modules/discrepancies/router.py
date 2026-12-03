from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.discrepancies import service as svc
from verifyai.modules.discrepancies.automatic import after_comparison
from verifyai.modules.discrepancies.schemas import PreliminaryReview
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/cases/{case_id}", tags=["preliminary-review"])

_read = require_permission(Permission.DISCREPANCIES_READ)
_review = require_permission(Permission.REVIEWS_MANAGE)


def _run_agents(request: Request, db: Session, case_id: uuid.UUID) -> None:
    """The agents follow every comparison (unless automatic analysis is switched off)."""
    state = request.app.state
    after_comparison(db, case_id, state.agent_registry if state.settings.auto_ai_analysis else None)


@router.get("/preliminary-review", response_model=PreliminaryReview)
def preliminary_review(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_read), db: Session = Depends(get_db),
) -> PreliminaryReview:  # fmt: skip
    """Latest deterministic comparison run: evidence matrix, discrepancies and outcome."""
    return svc.preliminary_review(db, actor, case_id, client_ip(request))


@router.post("/extraction-review/complete", response_model=PreliminaryReview)
def complete_extraction_review(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_review), db: Session = Depends(get_db),
) -> PreliminaryReview:  # fmt: skip
    """Close extraction review (every extracted value decided), move the case to
    PRELIMINARY_REVIEW and run the comparison rules."""
    view = svc.complete_extraction_review(db, actor, case_id, client_ip(request))
    _run_agents(request, db, case_id)
    return view


@router.post("/preliminary-review/run", response_model=PreliminaryReview)
def rerun(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_review), db: Session = Depends(get_db),
) -> PreliminaryReview:  # fmt: skip
    """Run the comparison rules again (a new, separately stored run)."""
    view = svc.rerun(db, actor, case_id, client_ip(request))
    _run_agents(request, db, case_id)
    return view
