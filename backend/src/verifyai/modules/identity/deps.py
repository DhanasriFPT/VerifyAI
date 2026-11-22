"""FastAPI dependencies: authentication, CSRF and permission checks (server-side)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import CsrfError, NotAuthenticatedError, PermissionDeniedError
from verifyai.core.security import digest_matches
from verifyai.db.session import get_db
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import AuthService, Principal

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def client_ip(request: Request) -> str | None:
    # Milestone 1 does not trust X-Forwarded-For; a trusted-proxy list is configured at deploy.
    return request.client.host if request.client else None


def get_auth_service(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> AuthService:
    return AuthService(db, settings, request.app.state.login_ip_limiter)


def current_principal(
    request: Request,
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings_dep),
) -> Principal:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise NotAuthenticatedError()
    principal = service.resolve(token)
    if principal is None:
        raise NotAuthenticatedError("Your session has expired. Please sign in again.")
    if request.method not in SAFE_METHODS and not digest_matches(
        request.headers.get(settings.csrf_header_name), principal.csrf_token_hash
    ):
        raise CsrfError()
    request.state.principal = principal
    return principal


def require_permission(permission: Permission) -> Callable[..., Principal]:
    def dependency(
        request: Request,
        principal: Principal = Depends(current_principal),
        db: Session = Depends(get_db),
    ) -> Principal:
        if permission not in principal.permissions:
            audit.record(
                db,
                AuditEvent(
                    action=AuditAction.PERMISSION_DENIED,
                    outcome=AuditOutcome.DENIED,
                    actor_type=ActorType.USER,
                    organization_id=principal.organization_id,
                    actor_id=principal.user_id,
                    ip_address=client_ip(request),
                    details={
                        "permission": permission.value,
                        "method": request.method,
                        "path": request.url.path,
                    },
                ),
            )
            db.commit()  # keep the denial audit even though the request fails
            raise PermissionDeniedError()
        return principal

    return dependency
