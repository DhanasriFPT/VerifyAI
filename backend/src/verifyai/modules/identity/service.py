"""Authentication: login, session resolution and logout.

Pre-tenant lookups (by email or session-token digest) use narrowly scoped SECURITY DEFINER
database functions; everything after that runs under the resolved tenant's RLS context.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import InvalidCredentialsError, TooManyRequestsError
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.core.security import (
    hash_password,
    needs_rehash,
    new_token,
    token_digest,
    verify_password,
)
from verifyai.db.session import set_tenant_context
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.identity.models import AuthSession, Organization, Role, User, UserRole
from verifyai.modules.identity.permissions import STAFF_ROLES, Permission, permissions_for

SESSION_TOUCH_INTERVAL = timedelta(seconds=60)


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    session_id: uuid.UUID
    email: str
    full_name: str
    roles: frozenset[str]
    permissions: frozenset[Permission]
    csrf_token_hash: bytes


@dataclass(frozen=True)
class IssuedSession:
    session_token: str
    csrf_token: str
    principal: Principal
    max_age_seconds: int


def _now() -> datetime:
    return datetime.now(UTC)


def load_role_codes(db: Session, user_id: uuid.UUID) -> frozenset[str]:
    rows = db.execute(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    ).scalars()
    return frozenset(rows)


class AuthService:
    def __init__(self, db: Session, settings: Settings, ip_limiter: SlidingWindowLimiter) -> None:
        self.db = db
        self.settings = settings
        self.ip_limiter = ip_limiter

    # -- login -------------------------------------------------------------------------------

    def _fail(
        self,
        *,
        reason: str,
        org_id: uuid.UUID | None,
        user_id: uuid.UUID | None,
        ip: str | None,
        error: Exception,
    ) -> Exception:
        audit.record(
            self.db,
            AuditEvent(
                action=AuditAction.LOGIN_FAILED,
                outcome=AuditOutcome.FAILURE,
                actor_type=ActorType.USER if user_id else ActorType.SYSTEM,
                organization_id=org_id,
                actor_id=user_id,
                entity_type="user" if user_id else None,
                entity_id=str(user_id) if user_id else None,
                ip_address=ip,
                details={"reason": reason},
            ),
        )
        # Persist the failure audit even though the request ends in an error response.
        self.db.commit()
        return error

    def login(
        self, email: str, password: str, ip: str | None, user_agent: str | None
    ) -> IssuedSession:
        email = email.strip().lower()
        if not self.ip_limiter.hit(ip or "unknown"):
            raise self._fail(
                reason="ip_rate_limited",
                org_id=None,
                user_id=None,
                ip=ip,
                error=TooManyRequestsError(),
            )

        row = self.db.execute(
            text("SELECT * FROM auth_lookup_user(:email)"), {"email": email}
        ).one_or_none()
        if row is None:
            verify_password(password, None)  # equalise timing
            raise self._fail(
                reason="unknown_account",
                org_id=None,
                user_id=None,
                ip=ip,
                error=InvalidCredentialsError(),
            )

        org_id: uuid.UUID = row.organization_id
        user_id: uuid.UUID = row.id
        set_tenant_context(self.db, org_id, user_id)
        now = _now()

        if row.status != "ACTIVE" or row.org_status != "ACTIVE":
            verify_password(password, None)
            raise self._fail(
                reason="account_inactive",
                org_id=org_id,
                user_id=user_id,
                ip=ip,
                error=InvalidCredentialsError(),
            )
        if row.locked_until is not None and row.locked_until > now:
            raise self._fail(
                reason="account_locked",
                org_id=org_id,
                user_id=user_id,
                ip=ip,
                error=TooManyRequestsError(),
            )

        user = self.db.get(User, user_id)
        assert user is not None  # visible under the tenant context just set

        if not verify_password(password, row.password_hash):
            user.failed_login_count += 1
            if user.failed_login_count >= self.settings.login_max_failures:
                user.failed_login_count = 0
                user.locked_until = now + timedelta(minutes=self.settings.login_lockout_minutes)
                audit.record(
                    self.db,
                    AuditEvent(
                        action=AuditAction.LOGIN_LOCKED,
                        outcome=AuditOutcome.FAILURE,
                        actor_type=ActorType.SYSTEM,
                        organization_id=org_id,
                        entity_type="user",
                        entity_id=str(user_id),
                        ip_address=ip,
                        details={"lockout_minutes": self.settings.login_lockout_minutes},
                    ),
                )
            raise self._fail(
                reason="bad_password",
                org_id=org_id,
                user_id=user_id,
                ip=ip,
                error=InvalidCredentialsError(),
            )

        roles = load_role_codes(self.db, user_id)
        if not roles & STAFF_ROLES:
            raise self._fail(
                reason="no_staff_role",
                org_id=org_id,
                user_id=user_id,
                ip=ip,
                error=InvalidCredentialsError(),
            )

        user.failed_login_count = 0
        user.locked_until = None
        if row.password_hash and needs_rehash(row.password_hash):
            user.password_hash = hash_password(password)
        return self.issue_session(user, roles, ip, user_agent)

    def issue_session(
        self, user: User, roles: frozenset[str], ip: str | None, user_agent: str | None
    ) -> IssuedSession:
        """Create a server-side session for an authenticated user (caller has verified them and
        set the tenant context). Used by login and by organization registration."""
        org_id, user_id, now = user.organization_id, user.id, _now()
        user.last_login_at = now
        session_token, csrf_token = new_token(), new_token()
        max_age = self.settings.session_absolute_timeout_hours * 3600
        session = AuthSession(
            organization_id=org_id,
            user_id=user_id,
            token_hash=token_digest(session_token),
            csrf_token_hash=token_digest(csrf_token),
            expires_at=now + timedelta(seconds=max_age),
            ip_address=ip,
            user_agent=(user_agent or "")[:256] or None,
        )
        self.db.add(session)
        self.db.flush()
        audit.record(
            self.db,
            AuditEvent(
                action=AuditAction.LOGIN_SUCCEEDED,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.USER,
                organization_id=org_id,
                actor_id=user_id,
                entity_type="auth_session",
                entity_id=str(session.id),
                ip_address=ip,
            ),
        )
        principal = Principal(
            user_id=user_id,
            organization_id=org_id,
            session_id=session.id,
            email=user.email,
            full_name=user.full_name,
            roles=roles,
            permissions=permissions_for(roles),
            csrf_token_hash=session.csrf_token_hash,
        )
        return IssuedSession(session_token, csrf_token, principal, max_age)

    # -- session resolution ------------------------------------------------------------------

    def resolve(self, session_token: str) -> Principal | None:
        row = self.db.execute(
            text("SELECT * FROM auth_lookup_session(:digest)"),
            {"digest": token_digest(session_token)},
        ).one_or_none()
        if row is None:
            return None
        now = _now()
        idle_limit = timedelta(minutes=self.settings.session_idle_timeout_minutes)
        if (
            row.revoked_at is not None
            or row.user_status != "ACTIVE"
            or row.org_status != "ACTIVE"
            or row.expires_at <= now
        ):
            return None

        set_tenant_context(self.db, row.organization_id, row.user_id)
        session = self.db.get(AuthSession, row.session_id)
        user = self.db.get(User, row.user_id)
        if session is None or user is None:
            return None
        if now - row.last_seen_at > idle_limit:
            session.revoked_at = now
            session.revoked_reason = "idle_timeout"
            self.db.commit()
            return None
        if now - row.last_seen_at > SESSION_TOUCH_INTERVAL:
            session.last_seen_at = now

        roles = load_role_codes(self.db, row.user_id)
        return Principal(
            user_id=row.user_id,
            organization_id=row.organization_id,
            session_id=row.session_id,
            email=user.email,
            full_name=user.full_name,
            roles=roles,
            permissions=permissions_for(roles),
            csrf_token_hash=row.csrf_token_hash,
        )

    def logout(self, principal: Principal, ip: str | None) -> None:
        session = self.db.get(AuthSession, principal.session_id)
        if session is not None and session.revoked_at is None:
            session.revoked_at = _now()
            session.revoked_reason = "logout"
        audit.record(
            self.db,
            AuditEvent(
                action=AuditAction.LOGOUT,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.USER,
                organization_id=principal.organization_id,
                actor_id=principal.user_id,
                entity_type="auth_session",
                entity_id=str(principal.session_id),
                ip_address=ip,
            ),
        )


def revoke_user_sessions(db: Session, user_id: uuid.UUID, reason: str) -> int:
    """Revoke every active staff session of a user (password reset, account disabled)."""
    result = db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now(), revoked_reason=reason)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def organization_name(db: Session, org_id: uuid.UUID) -> str:
    org = db.get(Organization, org_id)
    return org.name if org else ""
