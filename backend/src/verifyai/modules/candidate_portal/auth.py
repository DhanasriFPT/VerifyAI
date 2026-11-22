"""Candidate access: invitation acceptance and case-scoped candidate sessions.

The invitation token is single-use. Accepting it creates a server-side candidate session bound to
exactly one case; candidate sessions use their own cookies and can never act as staff sessions
(and vice versa). Pre-tenant lookups use narrow SECURITY DEFINER functions; everything afterwards
runs under the case's tenant context (RLS).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import AppError, InvalidStateError, TooManyRequestsError
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.core.security import new_token, token_digest
from verifyai.db.session import set_tenant_context
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.models import CandidateSession
from verifyai.modules.cases.domain import CaseStatus, InvalidTransitionError, check_transition
from verifyai.modules.cases.models import BgvCase, CaseInvitation, InvitationStatus
from verifyai.modules.identity.models import Organization

SESSION_TOUCH_INTERVAL = timedelta(seconds=60)

# Case statuses in which a (new) invitation link may be used.
CANDIDATE_ACCESS_STATUSES = frozenset(
    {
        CaseStatus.INVITED,
        CaseStatus.CONSENT_PENDING,
        CaseStatus.INFORMATION_PENDING,
        CaseStatus.DOCUMENTS_PENDING,
        # The analyst asked the candidate to clarify (Milestone 6): a new link is sent.
        CaseStatus.CLARIFICATION_REQUIRED,
    }
)

_UNAVAILABLE_MESSAGES = {
    "invalid": "This invitation link is invalid.",
    "already_used": (
        "This link has already been used. If you need to continue, ask the organization that "
        "invited you to send a new link."
    ),
    "expired": (
        "This invitation link has expired. Please contact the HR/BGV team for a new invitation."
    ),
    "revoked": "This invitation link is no longer active. Please contact the HR/BGV team.",
    "already_submitted": "This background verification information has already been submitted.",
    "case_not_open": "This verification is no longer accepting information.",
    "organization_inactive": "This verification is not available at the moment.",
}


# Case statuses after the candidate submitted (no more candidate changes through the link).
SUBMITTED_STATUSES = frozenset(
    {
        CaseStatus.AI_PROCESSING,
        CaseStatus.EXTRACTION_REVIEW,
        CaseStatus.PRELIMINARY_REVIEW,
        CaseStatus.ANALYST_REVIEW,
        CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION,
        CaseStatus.PRELIMINARY_REVIEW_COMPLETED,
    }
)


@dataclass(frozen=True)
class InvitationCheck:
    """Result of checking a token without using it (safe to show to whoever holds the link)."""

    state: str  # VALID or the unavailable reason
    message: str | None
    organization_name: str | None
    expires_at: datetime | None


class InvitationUnavailableError(AppError):
    status_code, code, title = 410, "invitation_unavailable", "Invitation link unavailable"


@dataclass(frozen=True)
class CandidatePrincipal:
    session_id: uuid.UUID
    organization_id: uuid.UUID
    case_id: uuid.UUID
    candidate_id: uuid.UUID
    csrf_token_hash: bytes


@dataclass(frozen=True)
class IssuedCandidateSession:
    session_token: str
    csrf_token: str
    principal: CandidatePrincipal
    max_age_seconds: int


def _now() -> datetime:
    return datetime.now(UTC)


def candidate_event(
    p: CandidatePrincipal,
    action: AuditAction,
    ip: str | None,
    details: dict[str, Any] | None = None,
    *,
    entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None,
    outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> AuditEvent:
    return AuditEvent(
        action=action,
        outcome=outcome,
        actor_type=ActorType.CANDIDATE,
        organization_id=p.organization_id,
        actor_id=p.candidate_id,
        entity_type=entity_type,
        entity_id=str(entity_id or p.case_id),
        case_id=p.case_id,
        ip_address=ip,
        details=details,
    )


def transition_as_candidate(
    db: Session, p: CandidatePrincipal, case: BgvCase, target: CaseStatus, ip: str | None
) -> None:
    source = CaseStatus(case.status)
    try:
        check_transition(source, target, ActorType.CANDIDATE.value)
    except InvalidTransitionError as exc:
        raise InvalidStateError(str(exc)) from exc
    case.status = target.value
    case.status_changed_at = _now()
    audit.record(
        db,
        candidate_event(
            p, AuditAction.CASE_STATUS_CHANGED, ip, {"from": source.value, "to": target.value}
        ),
    )


def revoke_case_sessions(db: Session, case_id: uuid.UUID, reason: str) -> int:
    """Revoke every active candidate session for a case (e.g. when the case is cancelled)."""
    result = db.execute(
        update(CandidateSession)
        .where(CandidateSession.case_id == case_id, CandidateSession.revoked_at.is_(None))
        .values(revoked_at=_now(), revoked_reason=reason)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _unavailable_reason(
    inv: CaseInvitation, case: BgvCase, org_status: str, now: datetime
) -> str | None:
    """Why this link cannot be used now (None = usable). Persists EXPIRED when it lapses."""
    status = InvitationStatus(inv.status)
    if org_status != "ACTIVE":
        return "organization_inactive"
    if inv.revoked_at is not None or status in (
        InvitationStatus.REVOKED,
        InvitationStatus.SEND_FAILED,  # never confirmed as sent: the link is not usable
    ):
        return "revoked"
    if status == InvitationStatus.USED:
        return "already_submitted"
    if not inv.reusable and (inv.accepted_at is not None or status == InvitationStatus.ACCEPTED):
        return "already_used"
    if status == InvitationStatus.EXPIRED or inv.expires_at <= now:
        inv.status = InvitationStatus.EXPIRED.value
        inv.token_ciphertext = None
        return "expired"
    if status not in (InvitationStatus.SENT, InvitationStatus.ACTIVE):
        return "invalid"  # CREATED / SEND_PENDING: not sent yet
    if CaseStatus(case.status) not in CANDIDATE_ACCESS_STATUSES:
        if CaseStatus(case.status) in SUBMITTED_STATUSES:
            return "already_submitted"
        return "case_not_open"
    return None


class CandidateAuthService:
    def __init__(self, db: Session, settings: Settings, ip_limiter: SlidingWindowLimiter) -> None:
        self.db = db
        self.settings = settings
        self.ip_limiter = ip_limiter

    def _reject(
        self,
        reason: str,
        ip: str | None,
        org_id: uuid.UUID | None = None,
        case_id: uuid.UUID | None = None,
        invitation_id: uuid.UUID | None = None,
    ) -> InvitationUnavailableError:
        self._record_rejection(reason, ip, org_id, case_id, invitation_id)
        self.db.commit()  # keep the audit record although the request fails
        return InvitationUnavailableError(_UNAVAILABLE_MESSAGES[reason], extra={"reason": reason})

    def _record_rejection(
        self,
        reason: str,
        ip: str | None,
        org_id: uuid.UUID | None = None,
        case_id: uuid.UUID | None = None,
        invitation_id: uuid.UUID | None = None,
    ) -> None:
        audit.record(
            self.db,
            AuditEvent(
                action=(
                    AuditAction.INVITATION_EXPIRED
                    if reason == "expired"
                    else AuditAction.CANDIDATE_INVITATION_REJECTED
                ),
                outcome=AuditOutcome.FAILURE,
                actor_type=ActorType.SYSTEM,
                organization_id=org_id,
                entity_type="case_invitation" if invitation_id else None,
                entity_id=str(invitation_id) if invitation_id else None,
                case_id=case_id,
                ip_address=ip,
                details={"reason": reason},
            ),
        )

    def accept(self, token: str, ip: str | None, user_agent: str | None) -> IssuedCandidateSession:
        if not self.ip_limiter.hit(ip or "unknown"):
            raise TooManyRequestsError()
        row = self.db.execute(
            text("SELECT * FROM candidate_lookup_invitation(:digest)"),
            {"digest": token_digest(token)},
        ).one_or_none()
        if row is None:
            raise self._reject("invalid", ip)

        org_id: uuid.UUID = row.organization_id
        set_tenant_context(self.db, org_id, None)
        # Lock the invitation and case so a link cannot be accepted twice concurrently.
        inv = self.db.execute(
            select(CaseInvitation).where(CaseInvitation.id == row.invitation_id).with_for_update()
        ).scalar_one()
        case = self.db.execute(
            select(BgvCase).where(BgvCase.id == inv.case_id).with_for_update()
        ).scalar_one()
        now = _now()
        # The link reached the application. Recorded for every open; the raw token never is.
        inv.opened_at = inv.opened_at or now
        audit.record(
            self.db,
            AuditEvent(
                action=AuditAction.INVITATION_OPENED,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.CANDIDATE,
                organization_id=org_id,
                actor_id=inv.candidate_id,
                entity_type="case_invitation",
                entity_id=str(inv.id),
                case_id=case.id,
                ip_address=ip,
            ),
        )
        reason = _unavailable_reason(inv, case, row.org_status, now)
        if reason:
            raise self._reject(reason, ip, org_id, case.id, inv.id)

        if inv.reusable:
            # Manually shared link: stays ACTIVE until submission, expiry or revocation. Each
            # reopen replaces the previous session, so only the latest browser stays signed in.
            inv.accepted_at = inv.accepted_at or now
            self.db.execute(
                update(CandidateSession)
                .where(
                    CandidateSession.invitation_id == inv.id,
                    CandidateSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revoked_reason="replaced_by_reopen")
            )
        else:
            inv.accepted_at = now
            inv.status = InvitationStatus.ACCEPTED.value
        session_token, csrf_token = new_token(), new_token()
        max_age = self.settings.candidate_session_absolute_timeout_hours * 3600
        session = CandidateSession(
            organization_id=org_id,
            case_id=case.id,
            candidate_id=case.candidate_id,
            invitation_id=inv.id,
            token_hash=token_digest(session_token),
            csrf_token_hash=token_digest(csrf_token),
            expires_at=now + timedelta(seconds=max_age),
            ip_address=ip,
            user_agent=(user_agent or "")[:256] or None,
        )
        self.db.add(session)
        self.db.flush()
        principal = CandidatePrincipal(
            session_id=session.id,
            organization_id=org_id,
            case_id=case.id,
            candidate_id=case.candidate_id,
            csrf_token_hash=session.csrf_token_hash,
        )
        audit.record(
            self.db,
            candidate_event(
                principal,
                AuditAction.INVITATION_ACCEPTED,
                ip,
                {"invitation_id": str(inv.id), "session_id": str(session.id)},
            ),
        )
        if case.status == CaseStatus.INVITED.value:
            transition_as_candidate(self.db, principal, case, CaseStatus.CONSENT_PENDING, ip)
        return IssuedCandidateSession(session_token, csrf_token, principal, max_age)

    def check(self, token: str, ip: str | None) -> InvitationCheck:
        """Validate a link without using it: no session and no change except recording that the
        link was opened (and persisting EXPIRED). Returns only what the start page needs."""
        if not self.ip_limiter.hit(ip or "unknown"):
            raise TooManyRequestsError()
        row = self.db.execute(
            text("SELECT * FROM candidate_lookup_invitation(:digest)"),
            {"digest": token_digest(token)},
        ).one_or_none()
        if row is None:
            self._record_rejection("invalid", ip)
            return InvitationCheck("invalid", _UNAVAILABLE_MESSAGES["invalid"], None, None)
        set_tenant_context(self.db, row.organization_id, None)
        inv = self.db.get(CaseInvitation, row.invitation_id)
        case = self.db.get(BgvCase, row.case_id)
        assert inv is not None and case is not None
        now = _now()
        inv.opened_at = inv.opened_at or now
        audit.record(
            self.db,
            AuditEvent(
                action=AuditAction.INVITATION_OPENED,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.CANDIDATE,
                organization_id=row.organization_id,
                actor_id=inv.candidate_id,
                entity_type="case_invitation",
                entity_id=str(inv.id),
                case_id=case.id,
                ip_address=ip,
                details={"stage": "link_checked"},
            ),
        )
        reason = _unavailable_reason(inv, case, row.org_status, now)
        if reason:
            self._record_rejection(reason, ip, row.organization_id, case.id, inv.id)
            return InvitationCheck(reason, _UNAVAILABLE_MESSAGES[reason], None, None)
        org = self.db.get(Organization, row.organization_id)
        return InvitationCheck("VALID", None, org.name if org else None, inv.expires_at)

    def resolve(self, session_token: str) -> CandidatePrincipal | None:
        row = self.db.execute(
            text("SELECT * FROM candidate_lookup_session(:digest)"),
            {"digest": token_digest(session_token)},
        ).one_or_none()
        now = _now()
        if (
            row is None
            or row.revoked_at is not None
            or row.org_status != "ACTIVE"
            or row.expires_at <= now
        ):
            return None
        set_tenant_context(self.db, row.organization_id, None)
        session = self.db.get(CandidateSession, row.session_id)
        if session is None:
            return None
        idle = timedelta(minutes=self.settings.candidate_session_idle_timeout_minutes)
        if now - row.last_seen_at > idle:
            session.revoked_at = now
            session.revoked_reason = "idle_timeout"
            self.db.commit()
            return None
        if now - row.last_seen_at > SESSION_TOUCH_INTERVAL:
            session.last_seen_at = now
        return CandidatePrincipal(
            session_id=row.session_id,
            organization_id=row.organization_id,
            case_id=row.case_id,
            candidate_id=row.candidate_id,
            csrf_token_hash=row.csrf_token_hash,
        )

    def logout(self, p: CandidatePrincipal, ip: str | None) -> None:
        session = self.db.get(CandidateSession, p.session_id)
        if session is not None and session.revoked_at is None:
            session.revoked_at = _now()
            session.revoked_reason = "logout"
        audit.record(
            self.db,
            candidate_event(
                p, AuditAction.CANDIDATE_LOGOUT, ip, entity_type="candidate_session",
                entity_id=p.session_id,
            ),
        )  # fmt: skip
