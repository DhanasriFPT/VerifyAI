from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.candidates import service
from verifyai.modules.candidates.schemas import (
    CandidateCreate,
    CandidateDetail,
    CandidateOut,
    CandidatePage,
)
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/candidates", tags=["candidates"])


@router.get("", response_model=CandidatePage)
def list_candidates(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    _: Principal = Depends(require_permission(Permission.CANDIDATES_READ)),
    db: Session = Depends(get_db),
) -> CandidatePage:
    return service.list_candidates(db, limit, cursor, q)


@router.post("", response_model=CandidateOut, status_code=status.HTTP_201_CREATED)
def create_candidate(
    body: CandidateCreate,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.CANDIDATES_MANAGE)),
    db: Session = Depends(get_db),
) -> CandidateOut:
    return service.create_candidate(db, actor, body, client_ip(request))


@router.get("/{candidate_id}", response_model=CandidateDetail)
def get_candidate(
    candidate_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.CANDIDATES_READ)),
    db: Session = Depends(get_db),
) -> CandidateDetail:
    return service.get_candidate(db, actor, candidate_id, client_ip(request))
