from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.users import service
from verifyai.modules.users.schemas import (
    InvitationOut,
    UserCreate,
    UserInvite,
    UserOut,
    UserPage,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=UserPage)
def list_users(
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    _: Principal = Depends(require_permission(Permission.USERS_READ)),
    db: Session = Depends(get_db),
) -> UserPage:
    return service.list_users(db, limit, cursor)


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: uuid.UUID,
    _: Principal = Depends(require_permission(Permission.USERS_READ)),
    db: Session = Depends(get_db),
) -> UserOut:
    return service.get_user(db, user_id)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.USERS_MANAGE)),
    db: Session = Depends(get_db),
) -> UserOut:
    return service.create_user(db, actor, body, client_ip(request))


@router.post("/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
def invite_user(
    body: UserInvite,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.USERS_MANAGE)),
    db: Session = Depends(get_db),
) -> InvitationOut:
    """Invite a staff user (HR by default). They activate the account and set a password."""
    return service.invite_user(
        db, request.app.state.settings, request.app.state.notifier, actor, body, client_ip(request)
    )


@router.post("/{user_id}/invitation/resend", response_model=InvitationOut)
def resend_invitation(
    user_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.USERS_MANAGE)),
    db: Session = Depends(get_db),
) -> InvitationOut:
    return service.resend_invitation(
        db,
        request.app.state.settings,
        request.app.state.notifier,
        actor,
        user_id,
        client_ip(request),
    )


@router.post("/{user_id}/disable", response_model=UserOut)
def disable_user(
    user_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.USERS_MANAGE)),
    db: Session = Depends(get_db),
) -> UserOut:
    """Disable a user: their sessions and open links are revoked immediately."""
    return service.disable_user(db, actor, user_id, client_ip(request))


@router.post("/{user_id}/enable", response_model=UserOut)
def enable_user(
    user_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(require_permission(Permission.USERS_MANAGE)),
    db: Session = Depends(get_db),
) -> UserOut:
    return service.enable_user(db, actor, user_id, client_ip(request))
