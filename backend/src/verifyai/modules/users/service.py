"""User administration within the caller's organization (RLS enforces the tenant boundary)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import ConflictError, InvalidStateError, NotFoundError
from verifyai.core.notifications import Notifier
from verifyai.core.pagination import decode_cursor, encode_cursor
from verifyai.core.security import hash_password
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.identity.account_email import staff_invitation_message
from verifyai.modules.identity.accounts import (
    account_link,
    email_exists,
    issue_token,
    revoke_open_tokens,
)
from verifyai.modules.identity.models import (
    Role,
    TokenPurpose,
    User,
    UserActionToken,
    UserRole,
    UserStatus,
)
from verifyai.modules.identity.permissions import RoleCode
from verifyai.modules.identity.service import (
    Principal,
    load_role_codes,
    organization_name,
    revoke_user_sessions,
)
from verifyai.modules.users.schemas import (
    InvitationOut,
    UserCreate,
    UserInvite,
    UserOut,
    UserPage,
)


def _invitation_expiry(db: Session, user: User) -> datetime | None:
    if user.status != UserStatus.INVITED:
        return None
    return db.execute(
        select(func.max(UserActionToken.expires_at)).where(
            UserActionToken.user_id == user.id,
            UserActionToken.purpose == TokenPurpose.INVITATION,
            UserActionToken.revoked_at.is_(None),
            UserActionToken.consumed_at.is_(None),
        )
    ).scalar_one_or_none()


def _out(db: Session, user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
        roles=sorted(load_role_codes(db, user.id)),
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        invitation_expires_at=_invitation_expiry(db, user),
    )


def list_users(db: Session, limit: int, cursor: str | None) -> UserPage:
    stmt = select(User).order_by(User.created_at, User.id).limit(limit + 1)
    if cursor:
        created_raw, id_raw = decode_cursor(cursor)
        created, uid = datetime.fromisoformat(str(created_raw)), uuid.UUID(str(id_raw))
        stmt = stmt.where(
            or_(User.created_at > created, and_(User.created_at == created, User.id > uid))
        )
    users = list(db.execute(stmt).scalars())
    next_cursor = None
    if len(users) > limit:
        users = users[:limit]
        last = users[-1]
        next_cursor = encode_cursor([last.created_at.isoformat(), str(last.id)])
    return UserPage(items=[_out(db, u) for u in users], next_cursor=next_cursor)


def get_user(db: Session, user_id: uuid.UUID) -> UserOut:
    user = db.get(User, user_id)  # other tenants' rows are invisible under RLS -> 404
    if user is None:
        raise NotFoundError("User not found")
    return _out(db, user)


def create_user(db: Session, actor: Principal, body: UserCreate, ip: str | None) -> UserOut:
    email = body.email.strip().lower()
    # Emails are globally unique; check via the definer function so the result does not depend
    # on which tenant owns the existing account (and does not reveal it).
    exists = db.execute(text("SELECT 1 FROM auth_lookup_user(:e)"), {"e": email}).first()
    if exists:
        raise ConflictError("A user with this email already exists")

    user = User(
        organization_id=actor.organization_id,
        email=email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        created_by=actor.user_id,
    )
    db.add(user)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:  # concurrent create with the same email
        raise ConflictError("A user with this email already exists") from exc
    role_ids: dict[str, uuid.UUID] = dict(
        db.execute(
            select(Role.code, Role.id).where(Role.code.in_([r.value for r in body.roles]))
        ).all()
    )
    for code in body.roles:
        db.add(
            UserRole(
                organization_id=actor.organization_id,
                user_id=user.id,
                role_id=role_ids[code.value],
                created_by=actor.user_id,
            )
        )
    db.flush()
    db.refresh(user)
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.USER_CREATED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="user",
            entity_id=str(user.id),
            ip_address=ip,
            details={"roles": [r.value for r in body.roles]},
        ),
    )
    return _out(db, user)


# --- invitations and account status (ADMIN: users:manage) -----------------------------------


def _event(
    actor: Principal,
    action: AuditAction,
    user_id: uuid.UUID,
    ip: str | None,
    details: dict[str, object] | None = None,
) -> AuditEvent:
    return AuditEvent(
        action=action,
        outcome=AuditOutcome.SUCCESS,
        actor_type=ActorType.USER,
        organization_id=actor.organization_id,
        actor_id=actor.user_id,
        entity_type="user",
        entity_id=str(user_id),
        ip_address=ip,
        details=details,
    )


def _get(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)  # users of other organizations are invisible under RLS -> 404
    if user is None:
        raise NotFoundError("User not found")
    return user


def _send_invitation(
    db: Session,
    settings: Settings,
    notifier: Notifier,
    actor: Principal,
    user: User,
    ip: str | None,
) -> InvitationOut:
    raw, expires_at = issue_token(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        purpose=TokenPurpose.INVITATION,
        ttl=timedelta(hours=settings.staff_invitation_ttl_hours),
        created_by=actor.user_id,
        ip=ip,
    )
    role_names = list(
        db.execute(
            select(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id)
            .order_by(Role.name)
        ).scalars()
    )
    # A delivery failure raises; the request transaction (user + token) is then rolled back.
    receipt = notifier.send(
        staff_invitation_message(
            to=user.email,
            full_name=user.full_name,
            organization_name=organization_name(db, user.organization_id),
            role_label=", ".join(role_names) or "a team member",
            link=account_link(settings, "/activate-account", raw),
            expires_at=expires_at,
        )
    )
    return InvitationOut(user=_out(db, user), expires_at=expires_at, delivery_mode=receipt.mode)


def invite_user(
    db: Session,
    settings: Settings,
    notifier: Notifier,
    actor: Principal,
    body: UserInvite,
    ip: str | None,
) -> InvitationOut:
    email = str(body.email).strip().lower()
    if email_exists(db, email):
        raise ConflictError("A user with this email already exists", extra={"field": "email"})
    user = User(
        organization_id=actor.organization_id,
        email=email,
        full_name=body.full_name,
        password_hash=None,
        status=UserStatus.INVITED,
        created_by=actor.user_id,
    )
    db.add(user)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "A user with this email already exists", extra={"field": "email"}
        ) from exc
    db.add(
        UserRole(
            organization_id=actor.organization_id,
            user_id=user.id,
            role_id=db.execute(select(Role.id).where(Role.code == body.role.value)).scalar_one(),
            created_by=actor.user_id,
        )
    )
    db.flush()
    db.refresh(user)
    audit.record(
        db, _event(actor, AuditAction.USER_INVITED, user.id, ip, {"role": body.role.value})
    )
    return _send_invitation(db, settings, notifier, actor, user, ip)


def resend_invitation(
    db: Session,
    settings: Settings,
    notifier: Notifier,
    actor: Principal,
    user_id: uuid.UUID,
    ip: str | None,
) -> InvitationOut:
    user = _get(db, user_id)
    if user.status != UserStatus.INVITED:
        raise InvalidStateError("Only accounts waiting for activation can be sent a new invitation")
    audit.record(db, _event(actor, AuditAction.USER_INVITATION_RESENT, user.id, ip))
    return _send_invitation(db, settings, notifier, actor, user, ip)


def _active_admin_count(db: Session) -> int:
    return int(
        db.execute(
            select(func.count(func.distinct(User.id)))
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.code == RoleCode.ADMIN.value, User.status == UserStatus.ACTIVE)
        ).scalar_one()
    )


def disable_user(db: Session, actor: Principal, user_id: uuid.UUID, ip: str | None) -> UserOut:
    user = _get(db, user_id)
    if user.id == actor.user_id:
        raise InvalidStateError("You cannot disable your own account")
    if user.status == UserStatus.DISABLED:
        return _out(db, user)
    if (
        user.status == UserStatus.ACTIVE
        and RoleCode.ADMIN.value in load_role_codes(db, user.id)
        and _active_admin_count(db) <= 1
    ):
        raise InvalidStateError("An organization must keep at least one active administrator")
    previous = user.status
    user.status = UserStatus.DISABLED
    revoked = revoke_user_sessions(db, user.id, "user_disabled")
    revoke_open_tokens(db, user.id, None, "user_disabled")
    db.flush()
    audit.record(
        db,
        _event(
            actor,
            AuditAction.USER_DISABLED,
            user.id,
            ip,
            {"from": previous, "sessions_revoked": revoked},
        ),
    )
    return _out(db, user)


def enable_user(db: Session, actor: Principal, user_id: uuid.UUID, ip: str | None) -> UserOut:
    user = _get(db, user_id)
    if user.status != UserStatus.DISABLED:
        return _out(db, user)
    # An account that never set a password goes back to INVITED (send it a new invitation).
    user.status = UserStatus.ACTIVE if user.password_hash else UserStatus.INVITED
    user.failed_login_count = 0
    user.locked_until = None
    db.flush()
    audit.record(db, _event(actor, AuditAction.USER_ENABLED, user.id, ip, {"to": user.status}))
    return _out(db, user)
