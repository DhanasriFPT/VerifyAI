from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.db.session import get_db
from verifyai.modules.cases import invitation_links as links
from verifyai.modules.cases import management as svc
from verifyai.modules.cases.domain import CaseStatus
from verifyai.modules.cases.invitation_links import InvitationLinkOut
from verifyai.modules.cases.management_schemas import (
    ActivityItem,
    AssignmentUpdate,
    CancelRequest,
    CaseCreate,
    CaseDetail,
    CaseOptions,
    CasePage,
    RequirementsUpdate,
)
from verifyai.modules.identity.deps import client_ip, get_settings_dep, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/cases", tags=["cases"])

# Case-list outcome filter; NOT_STARTED = no preliminary outcome yet.
OutcomeFilter = Literal["NO_MISMATCH_DETECTED", "REVIEW_REQUIRED", "INCOMPLETE", "NOT_STARTED"]

_read = require_permission(Permission.CASES_READ)
_manage = require_permission(Permission.CASES_MANAGE)


@router.get("", response_model=CasePage)
def list_cases(
    status_filter: list[CaseStatus] | None = Query(
        default=None, alias="status", description="Repeat to match any of several statuses."
    ),
    outcome: list[OutcomeFilter] | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    assigned_to_me: bool = False,
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    actor: Principal = Depends(_read),
    db: Session = Depends(get_db),
) -> CasePage:
    return svc.list_cases(
        db, actor, limit=limit, cursor=cursor, status=status_filter, q=q,
        assigned_to_me=assigned_to_me, outcome=list(outcome) if outcome else None,
    )  # fmt: skip


@router.get("/options", response_model=CaseOptions)
def case_options(
    request: Request, _: Principal = Depends(_manage), db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> CaseOptions:  # fmt: skip
    return svc.case_options(db, request.app.state.notifier.mode, settings.invitation_ttl_hours)


@router.post("", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(
    body: CaseCreate, request: Request, actor: Principal = Depends(_manage),
    db: Session = Depends(get_db),
) -> CaseDetail:  # fmt: skip
    return svc.create_case(db, actor, body, client_ip(request))


@router.get("/{case_id}", response_model=CaseDetail)
def get_case(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_read),
    db: Session = Depends(get_db),
) -> CaseDetail:  # fmt: skip
    return svc.get_case(db, actor, case_id, client_ip(request))


@router.get("/{case_id}/activity", response_model=list[ActivityItem])
def case_activity(
    case_id: uuid.UUID, _: Principal = Depends(_read), db: Session = Depends(get_db)
) -> list[ActivityItem]:
    return svc.case_activity(db, case_id)


@router.put("/{case_id}/requirements", response_model=CaseDetail)
def set_requirements(
    case_id: uuid.UUID, body: RequirementsUpdate, request: Request,
    actor: Principal = Depends(_manage), db: Session = Depends(get_db),
) -> CaseDetail:  # fmt: skip
    return svc.set_requirements(db, actor, case_id, body, client_ip(request))


@router.post("/{case_id}/assign", response_model=CaseDetail)
def assign(
    case_id: uuid.UUID, body: AssignmentUpdate, request: Request,
    actor: Principal = Depends(_manage), db: Session = Depends(get_db),
) -> CaseDetail:  # fmt: skip
    return svc.assign(db, actor, case_id, body, client_ip(request))


@router.post("/{case_id}/invite", response_model=CaseDetail)
def invite(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_manage),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings_dep),
) -> CaseDetail:  # fmt: skip
    return svc.invite(db, actor, case_id, client_ip(request), settings, request.app.state.notifier)


# --- candidate invitation link shared manually (no email) ---------------------------------------


@router.get("/{case_id}/invitation-link", response_model=InvitationLinkOut)
def get_invitation_link(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_manage),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings_dep),
) -> InvitationLinkOut:  # fmt: skip
    """Current candidate link and its status (the URL only while it is ACTIVE)."""
    return links.get_link(db, actor, case_id, client_ip(request), settings)


@router.post("/{case_id}/invitation-link", response_model=InvitationLinkOut)
def generate_invitation_link(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_manage),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings_dep),
) -> InvitationLinkOut:  # fmt: skip
    """Return the ACTIVE link, or generate one (never a second live link)."""
    return links.generate_link(db, actor, case_id, client_ip(request), settings)


@router.post("/{case_id}/invitation-link/regenerate", response_model=InvitationLinkOut)
def regenerate_invitation_link(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_manage),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings_dep),
) -> InvitationLinkOut:  # fmt: skip
    """Revoke the current link and generate a new one."""
    return links.regenerate_link(db, actor, case_id, client_ip(request), settings)


@router.post("/{case_id}/invitation-link/revoke", response_model=InvitationLinkOut)
def revoke_invitation_link(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_manage),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings_dep),
) -> InvitationLinkOut:  # fmt: skip
    """Revoke the current link; candidate sessions opened from it end too."""
    return links.revoke_link(db, actor, case_id, client_ip(request), settings)


@router.post("/{case_id}/cancel", response_model=CaseDetail)
def cancel(
    case_id: uuid.UUID, body: CancelRequest, request: Request,
    actor: Principal = Depends(_manage), db: Session = Depends(get_db),
) -> CaseDetail:  # fmt: skip
    return svc.cancel(db, actor, case_id, body.reason, client_ip(request))
