"""Organization self-registration, staff invitation tokens and password reset.

* Registration creates a new organization and its first user, who always receives the ADMIN role.
  The public request cannot choose a role.
* Invitations and password resets use single-use, expiring tokens. Only the SHA-256 digest is
  stored; the raw token is only in the emailed link (URL fragment, so it never reaches server
  logs) and in the request body when it is used.
* Pre-tenant steps use narrow SECURITY DEFINER functions (``auth_register_organization``,
  ``auth_lookup_user``, ``auth_lookup_action_token``); everything else runs under the
  organization's RLS context.
"""

from __future__ import annotations

import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import (
    AppError,
    ConflictError,
    TooManyRequestsError,
    UnprocessableError,
)
from verifyai.core.masking import mask_email
from verifyai.core.notifications import NotificationDeliveryError, Notifier
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.core.security import hash_password, new_token, token_digest
from verifyai.db.session import set_tenant_context
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.identity.account_email import password_reset_message
from verifyai.modules.identity.models import (
    Role,
    TokenPurpose,
    User,
    UserActionToken,
    UserRole,
    UserStatus,
)
from verifyai.modules.identity.permissions import STAFF_ROLES, RoleCode
from verifyai.modules.identity.schemas import RegisterOrganizationRequest
from verifyai.modules.identity.service import (
    AuthService,
    IssuedSession,
    load_role_codes,
    revoke_user_sessions,
)

logger = logging.getLogger("verifyai.accounts")

_TOKEN_MESSAGES = {
    "invalid": "This link is not valid. Check that you opened the full link from your email.",
    "already_used": "This link has already been used.",
    "expired": "This link has expired. Ask for a new one.",
    "revoked": "This link is no longer active. Use the most recent link you were sent.",
    "account_inactive": "This account is not active. Contact your organization's administrator.",
    "organization_inactive": "This organization is not active at the moment.",
}


class AccountTokenUnavailableError(AppError):
    status_code, code, title = 410, "account_token_unavailable", "Link unavailable"


def _now() -> datetime:
    return datetime.now(UTC)


def _slug(domain: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", domain.lower()).strip("-")[:50] or "org"
    return f"{base}-{secrets.token_hex(3)}"


def _role_id(db: Session, code: RoleCode) -> uuid.UUID:
    return db.execute(select(Role.id).where(Role.code == code.value)).scalar_one()


def email_exists(db: Session, email: str) -> bool:
    """Global (cross-tenant) existence check that does not reveal which tenant owns the email."""
    return db.execute(text("SELECT 1 FROM auth_lookup_user(:e)"), {"e": email}).first() is not None


# --- tokens ---------------------------------------------------------------------------------


def revoke_open_tokens(db: Session, user_id: uuid.UUID, purpose: str | None, reason: str) -> int:
    stmt = update(UserActionToken).where(
        UserActionToken.user_id == user_id,
        UserActionToken.consumed_at.is_(None),
        UserActionToken.revoked_at.is_(None),
    )
    if purpose is not None:
        stmt = stmt.where(UserActionToken.purpose == purpose)
    result = db.execute(stmt.values(revoked_at=_now(), revoked_reason=reason))
    return int(getattr(result, "rowcount", 0) or 0)


def issue_token(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    purpose: str,
    ttl: timedelta,
    created_by: uuid.UUID | None,
    ip: str | None,
) -> tuple[str, datetime]:
    """Create a new token for ``purpose``, superseding any open token of the same purpose."""
    revoke_open_tokens(db, user_id, purpose, "superseded")
    raw, expires_at = new_token(), _now() + ttl
    db.add(
        UserActionToken(
            organization_id=organization_id,
            user_id=user_id,
            purpose=purpose,
            token_hash=token_digest(raw),
            expires_at=expires_at,
            created_by=created_by,
            requested_ip=ip,
        )
    )
    db.flush()
    return raw, expires_at


def account_link(settings: Settings, path: str, raw_token: str) -> str:
    # Fragment (#token=...) so the token is never sent to a server in a URL or Referer header.
    return f"{settings.public_app_url.rstrip('/')}{path}#token={raw_token}"


def _consume(
    db: Session, raw_token: str, purpose: str, ip: str | None
) -> tuple[UserActionToken, User]:
    """Validate and lock a token. Sets the tenant context. Raises with a specific reason."""
    row = db.execute(
        text("SELECT * FROM auth_lookup_action_token(:d)"), {"d": token_digest(raw_token)}
    ).one_or_none()
    now = _now()
    reason: str | None = None
    expected_user_status = UserStatus.INVITED if purpose == TokenPurpose.INVITATION else "ACTIVE"
    if row is None or row.purpose != purpose:
        reason = "invalid"
    elif row.consumed_at is not None:
        reason = "already_used"
    elif row.revoked_at is not None:
        reason = "revoked"
    elif row.expires_at <= now:
        reason = "expired"
    elif row.org_status != "ACTIVE":
        reason = "organization_inactive"
    elif row.user_status != expected_user_status:
        reason = "account_inactive"

    if reason is None and row is not None:
        set_tenant_context(db, row.organization_id, row.user_id)
        token = db.get(UserActionToken, row.token_id, with_for_update=True)
        user = db.get(User, row.user_id, with_for_update=True)
        if token is None or user is None or token.consumed_at is not None:
            reason = "already_used"  # lost a race with a concurrent request
        else:
            token.consumed_at = now
            return token, user

    reason = reason or "invalid"
    org_id = row.organization_id if row is not None else None
    set_tenant_context(db, org_id, None)
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.ACCOUNT_TOKEN_REJECTED,
            outcome=AuditOutcome.FAILURE,
            actor_type=ActorType.SYSTEM,
            organization_id=org_id,
            entity_type="user" if row is not None else None,
            entity_id=str(row.user_id) if row is not None else None,
            ip_address=ip,
            details={"purpose": purpose, "reason": reason},
        ),
    )
    db.commit()  # keep the rejection audit although the request fails
    raise AccountTokenUnavailableError(_TOKEN_MESSAGES[reason], extra={"reason": reason})


def _check_rate(limiter: SlidingWindowLimiter, key: str) -> None:
    if not limiter.hit(key):
        raise TooManyRequestsError()


# --- registration ---------------------------------------------------------------------------


def register_organization(
    db: Session,
    auth: AuthService,
    limiter: SlidingWindowLimiter,
    body: RegisterOrganizationRequest,
    ip: str | None,
    user_agent: str | None,
) -> IssuedSession:
    _check_rate(limiter, f"register:{ip or 'unknown'}")
    email = str(body.work_email).strip().lower()
    if email_exists(db, email):
        raise ConflictError(
            "An account with this email already exists. Sign in, or use Forgot password.",
            extra={"field": "work_email"},
        )
    try:
        with db.begin_nested():
            org_id: uuid.UUID = db.execute(
                text("SELECT auth_register_organization(:n, :s, :d)"),
                {"n": body.organization_name, "s": _slug(body.company_domain),
                 "d": body.company_domain},
            ).scalar_one()  # fmt: skip
    except IntegrityError as exc:
        raise ConflictError(
            "An organization with this domain is already registered. Ask its administrator to "
            "invite you.",
            extra={"field": "company_domain"},
        ) from exc

    set_tenant_context(db, org_id, None)
    user = User(
        organization_id=org_id,
        email=email,
        full_name=body.admin_name,
        password_hash=hash_password(body.password),
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:  # concurrent registration with the same email
        raise ConflictError(
            "An account with this email already exists.", extra={"field": "work_email"}
        ) from exc
    set_tenant_context(db, org_id, user.id)
    # The first user of a newly registered organization is always its administrator.
    db.add(
        UserRole(
            organization_id=org_id,
            user_id=user.id,
            role_id=_role_id(db, RoleCode.ADMIN),
            created_by=user.id,
        )
    )
    db.flush()
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.ORGANIZATION_REGISTERED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=org_id,
            actor_id=user.id,
            entity_type="organization",
            entity_id=str(org_id),
            ip_address=ip,
            details={"domain": body.company_domain, "admin_role": RoleCode.ADMIN.value},
        ),
    )
    return auth.issue_session(user, frozenset({RoleCode.ADMIN.value}), ip, user_agent)


# --- password reset -------------------------------------------------------------------------


def request_password_reset(
    db: Session,
    settings: Settings,
    notifier: Notifier,
    limiter: SlidingWindowLimiter,
    email: str,
    ip: str | None,
) -> None:
    """Always completes the same way for the caller, whether or not the account exists."""
    email = email.strip().lower()
    _check_rate(limiter, f"forgot:{ip or 'unknown'}")
    if not limiter.hit(f"forgot-email:{email}"):
        return  # silently drop floods against one mailbox (same response as success)
    row = db.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": email}).one_or_none()
    if row is None or row.status != UserStatus.ACTIVE or row.org_status != "ACTIVE":
        return
    set_tenant_context(db, row.organization_id, row.id)
    if not load_role_codes(db, row.id) & STAFF_ROLES:
        return
    user = db.get(User, row.id)
    assert user is not None
    raw, expires_at = issue_token(
        db,
        organization_id=row.organization_id,
        user_id=row.id,
        purpose=TokenPurpose.PASSWORD_RESET,
        ttl=timedelta(minutes=settings.password_reset_ttl_minutes),
        created_by=None,
        ip=ip,
    )
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.PASSWORD_RESET_REQUESTED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.SYSTEM,
            organization_id=row.organization_id,
            entity_type="user",
            entity_id=str(row.id),
            ip_address=ip,
            details={"expires_at": expires_at.isoformat()},
        ),
    )
    message = password_reset_message(
        to=user.email,
        full_name=user.full_name,
        link=account_link(settings, "/reset-password", raw),
        expires_at=expires_at,
    )
    try:
        notifier.send(message)
    except NotificationDeliveryError:
        # Do not reveal the failure to an anonymous caller; the token simply goes unused.
        logger.warning("password_reset_email_failed", extra={"to": mask_email(user.email)})


def reset_password(
    db: Session, limiter: SlidingWindowLimiter, raw_token: str, password: str, ip: str | None
) -> None:
    _check_rate(limiter, f"token:{ip or 'unknown'}")
    _, user = _consume(db, raw_token, TokenPurpose.PASSWORD_RESET, ip)
    user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    revoke_open_tokens(db, user.id, TokenPurpose.PASSWORD_RESET, "used_other")
    revoked = revoke_user_sessions(db, user.id, "password_reset")
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.PASSWORD_RESET_COMPLETED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=user.organization_id,
            actor_id=user.id,
            entity_type="user",
            entity_id=str(user.id),
            ip_address=ip,
            details={"sessions_revoked": revoked},
        ),
    )


# --- staff invitation acceptance ------------------------------------------------------------


def accept_invitation(
    db: Session, limiter: SlidingWindowLimiter, raw_token: str, password: str, ip: str | None
) -> str:
    """Activate an invited account with the chosen password. Returns the account email."""
    _check_rate(limiter, f"token:{ip or 'unknown'}")
    _, user = _consume(db, raw_token, TokenPurpose.INVITATION, ip)
    if password.strip().lower() == user.email:
        # Not consumed: the transaction is rolled back by the error.
        raise UnprocessableError(
            "Choose a password that is different from your email address",
            extra={"field": "password"},
        )
    user.password_hash = hash_password(password)
    user.status = UserStatus.ACTIVE
    user.failed_login_count = 0
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.USER_INVITATION_ACCEPTED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=user.organization_id,
            actor_id=user.id,
            entity_type="user",
            entity_id=str(user.id),
            ip_address=ip,
        ),
    )
    return user.email
