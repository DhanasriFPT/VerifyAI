"""FastAPI dependencies for the candidate portal (separate from staff authentication)."""

from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import CsrfError, NotAuthenticatedError
from verifyai.core.security import digest_matches
from verifyai.db.session import get_db
from verifyai.modules.candidate_portal.auth import CandidateAuthService, CandidatePrincipal
from verifyai.modules.identity.deps import SAFE_METHODS, get_settings_dep


def get_candidate_auth(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> CandidateAuthService:
    return CandidateAuthService(db, settings, request.app.state.invitation_ip_limiter)


def current_candidate(
    request: Request,
    service: CandidateAuthService = Depends(get_candidate_auth),
    settings: Settings = Depends(get_settings_dep),
) -> CandidatePrincipal:
    token = request.cookies.get(settings.candidate_session_cookie_name)
    if not token:
        raise NotAuthenticatedError()
    principal = service.resolve(token)
    if principal is None:
        raise NotAuthenticatedError(
            "Your session has ended. Open the most recent link from your invitation email."
        )
    if request.method not in SAFE_METHODS and not digest_matches(
        request.headers.get(settings.csrf_header_name), principal.csrf_token_hash
    ):
        raise CsrfError()
    request.state.candidate = principal
    return principal
