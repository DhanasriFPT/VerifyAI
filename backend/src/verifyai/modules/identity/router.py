from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.db.session import get_db
from verifyai.modules.identity import accounts
from verifyai.modules.identity.deps import (
    client_ip,
    current_principal,
    get_auth_service,
    get_settings_dep,
)
from verifyai.modules.identity.schemas import (
    AccountMessage,
    ForgotPasswordRequest,
    LoginRequest,
    MeOrganization,
    MeResponse,
    MeUser,
    RegisterOrganizationRequest,
    TokenPasswordRequest,
)
from verifyai.modules.identity.service import (
    AuthService,
    IssuedSession,
    Principal,
    organization_name,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _me(db: Session, p: Principal) -> MeResponse:
    return MeResponse(
        user=MeUser(id=p.user_id, email=p.email, full_name=p.full_name),
        organization=MeOrganization(
            id=p.organization_id, name=organization_name(db, p.organization_id)
        ),
        roles=sorted(p.roles),
        permissions=sorted(perm.value for perm in p.permissions),
    )


def _set_session_cookies(response: Response, settings: Settings, issued: IssuedSession) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        issued.session_token,
        max_age=issued.max_age_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api",
    )
    # Readable by the SPA so it can echo it in the X-CSRF-Token header (synchronizer token).
    response.set_cookie(
        settings.csrf_cookie_name,
        issued.csrf_token,
        max_age=issued.max_age_seconds,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


@router.post("/login", response_model=MeResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings_dep),
    db: Session = Depends(get_db),
) -> MeResponse:
    issued = service.login(
        body.email, body.password, client_ip(request), request.headers.get("user-agent")
    )
    _set_session_cookies(response, settings, issued)
    return _me(db, issued.principal)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    principal: Principal = Depends(current_principal),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    service.logout(principal, client_ip(request))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(settings.session_cookie_name, path="/api")
    response.delete_cookie(settings.csrf_cookie_name, path="/")
    return response


@router.get("/me", response_model=MeResponse)
def me(
    principal: Principal = Depends(current_principal), db: Session = Depends(get_db)
) -> MeResponse:
    return _me(db, principal)


# --- public account endpoints (allowlisted in main.PUBLIC_ROUTES, rate-limited per IP) ----------

FORGOT_MESSAGE = (
    "If an active account uses this email address, a password reset link has been sent to it."
)


@router.post(
    "/register-organization", response_model=MeResponse, status_code=status.HTTP_201_CREATED
)
def register_organization(
    body: RegisterOrganizationRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings_dep),
    db: Session = Depends(get_db),
) -> MeResponse:
    """Register a new organization. Its first user always becomes the organization ADMIN."""
    issued = accounts.register_organization(
        db, service, request.app.state.registration_limiter, body, client_ip(request),
        request.headers.get("user-agent"),
    )  # fmt: skip
    _set_session_cookies(response, settings, issued)
    return _me(db, issued.principal)


@router.post(
    "/password/forgot", response_model=AccountMessage, status_code=status.HTTP_202_ACCEPTED
)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    settings: Settings = Depends(get_settings_dep),
    db: Session = Depends(get_db),
) -> AccountMessage:
    accounts.request_password_reset(
        db, settings, request.app.state.notifier, request.app.state.account_token_limiter,
        str(body.email), client_ip(request),
    )  # fmt: skip
    return AccountMessage(message=FORGOT_MESSAGE)


@router.post("/password/reset", response_model=AccountMessage)
def reset_password(
    body: TokenPasswordRequest, request: Request, db: Session = Depends(get_db)
) -> AccountMessage:
    accounts.reset_password(
        db, request.app.state.account_token_limiter, body.token, body.password, client_ip(request)
    )
    return AccountMessage(message="Your password has been changed. Sign in with the new password.")


@router.post("/invitations/accept", response_model=AccountMessage)
def accept_invitation(
    body: TokenPasswordRequest, request: Request, db: Session = Depends(get_db)
) -> AccountMessage:
    email = accounts.accept_invitation(
        db, request.app.state.account_token_limiter, body.token, body.password, client_ip(request)
    )
    return AccountMessage(message=f"Your account {email} is active. Sign in to continue.")
