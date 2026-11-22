"""Candidate invitation links that HR shares manually (WhatsApp, Teams, SMS...) - no email needed.

This is the "manual sharing" channel of the invitation service. Emailed invitations
(``management.invite``) use the same ``case_invitations`` table, token scheme, expiry setting and
candidate acceptance flow; adding email delivery later does not change this module.

Security:
* The token is 256 bits from ``secrets`` (``core.security.new_token``); the URL carries only the
  opaque token - no case, candidate or organization identifiers.
* Lookup uses only the SHA-256 digest (``token_hash``). So that HR can copy an existing active
  link again, the token is also kept AES-GCM encrypted with the document encryption key (bound to
  the invitation id) while the link is ACTIVE; the copy is erased when the link is revoked,
  replaced, used or expires. The raw token is never logged or audited.
* At most one live link per case (database partial unique index); generating while an ACTIVE link
  exists returns that link instead of creating another.
* Only HR/Admin who may manage the case (``cases:manage`` + assigned HR, creator or admin) can
  view, generate, regenerate or revoke. Revoking also ends candidate sessions opened from it.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import InvalidStateError
from verifyai.core.security import new_token, token_digest
from verifyai.modules.audit.service import AuditAction
from verifyai.modules.candidate_portal.auth import CANDIDATE_ACCESS_STATUSES
from verifyai.modules.candidate_portal.models import CandidateSession
from verifyai.modules.cases.domain import CaseStatus
from verifyai.modules.cases.management import (
    _audit,
    _can_manage,
    _get_case,
    _latest_invitation,
    _now,
    _require_manage,
    _required_types,
    _revoke_active_invitations,
    _transition,
)
from verifyai.modules.cases.models import (
    LIVE_INVITATION_STATUSES,
    BgvCase,
    CaseInvitation,
    DeliveryStatus,
    InvitationStatus,
)
from verifyai.modules.documents.storage import decode_key
from verifyai.modules.identity.models import User
from verifyai.modules.identity.service import Principal

CANDIDATE_INVITE_PATH = "/candidate/invite/"
MANUAL = "MANUAL"

LinkStatus = Literal["NONE", "ACTIVE", "USED", "EXPIRED", "REVOKED"]


class InvitationLinkOut(BaseModel):
    """The case's current candidate invitation link, as HR/Admin see it."""

    case_id: uuid.UUID
    status: LinkStatus = Field(description="NONE when no link has been generated yet.")
    channel: Literal["MANUAL", "EMAIL"] | None = Field(
        default=None, description="MANUAL = shared by HR; EMAIL = sent by the email service."
    )
    invitation_url: str | None = Field(
        default=None, description="Only for an ACTIVE manually shared link."
    )
    created_at: datetime | None = None
    created_by_name: str | None = None
    expires_at: datetime | None = None
    used_at: datetime | None = None
    revoked_at: datetime | None = None
    expiry_hours: int = Field(description="Validity of a newly generated link.")
    can_manage: bool = Field(description="The caller may generate, regenerate or revoke.")
    can_generate: bool = Field(description="The case is at a stage where a link can be used.")


# --- token copy (AES-GCM) ------------------------------------------------------------------------


def _aead(settings: Settings) -> AESGCM:
    if settings.document_encryption_key is None:
        raise RuntimeError("VERIFYAI_DOCUMENT_ENCRYPTION_KEY is required for candidate links")
    return AESGCM(decode_key(settings.document_encryption_key.get_secret_value()))


def _seal(settings: Settings, invitation_id: uuid.UUID, token: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + _aead(settings).encrypt(nonce, token.encode(), invitation_id.bytes)


def _open(settings: Settings, inv: CaseInvitation) -> str | None:
    if not inv.token_ciphertext:
        return None
    nonce, sealed = inv.token_ciphertext[:12], inv.token_ciphertext[12:]
    try:
        token = _aead(settings).decrypt(nonce, sealed, inv.id.bytes).decode()
    except InvalidTag:
        return None
    return token if token_digest(token) == inv.token_hash else None


def invitation_url(settings: Settings, token: str) -> str:
    return f"{settings.public_app_url.rstrip('/')}{CANDIDATE_INVITE_PATH}{token}"


# --- queries -------------------------------------------------------------------------------------


def _status(inv: CaseInvitation) -> LinkStatus:
    s = InvitationStatus(inv.status)
    if s in LIVE_INVITATION_STATUSES:
        return "EXPIRED" if inv.expires_at <= _now() else "ACTIVE"
    if s in (InvitationStatus.USED, InvitationStatus.ACCEPTED):
        return "USED"
    if s == InvitationStatus.EXPIRED:
        return "EXPIRED"
    return "REVOKED"  # REVOKED, SEND_FAILED (never usable)


def _can_generate(case: BgvCase) -> bool:
    status = CaseStatus(case.status)
    return status == CaseStatus.DRAFT or status in CANDIDATE_ACCESS_STATUSES


def _out(db: Session, actor: Principal, case: BgvCase, settings: Settings) -> InvitationLinkOut:
    inv = _latest_invitation(db, case.id)
    manage = _can_manage(actor, case)
    base = {
        "case_id": case.id, "expiry_hours": settings.invitation_ttl_hours,
        "can_manage": manage, "can_generate": manage and _can_generate(case),
    }  # fmt: skip
    if inv is None:
        return InvitationLinkOut(status="NONE", **base)
    status = _status(inv)
    token = _open(settings, inv) if status == "ACTIVE" and manage else None
    creator = db.get(User, inv.created_by) if inv.created_by else None
    return InvitationLinkOut(
        status=status,
        channel=MANUAL if inv.delivery_mode == MANUAL else "EMAIL",
        invitation_url=invitation_url(settings, token) if token else None,
        created_at=inv.created_at, created_by_name=creator.full_name if creator else None,
        expires_at=inv.expires_at, used_at=inv.used_at or inv.accepted_at,
        revoked_at=inv.revoked_at, **base,
    )  # fmt: skip


def get_link(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None, settings: Settings
) -> InvitationLinkOut:
    case = _get_case(db, case_id)
    _require_manage(db, actor, case, ip, "view_invitation_link")
    return _out(db, actor, case, settings)


# --- commands ------------------------------------------------------------------------------------


def _locked_case(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None, attempted: str
) -> BgvCase:
    case = _get_case(db, case_id)
    _require_manage(db, actor, case, ip, attempted)
    db.refresh(case, with_for_update=True)  # one link operation per case at a time
    return case


def _require_generatable(db: Session, case: BgvCase) -> None:
    if not _can_generate(case):
        raise InvalidStateError(
            "A candidate link can only be generated while the candidate still has steps to complete"
        )
    if not _required_types(db, case.id):
        raise InvalidStateError("Select the required evidence before inviting the candidate")


def _end_sessions(db: Session, invitation_ids: list[uuid.UUID], reason: str) -> None:
    if invitation_ids:
        db.execute(
            update(CandidateSession)
            .where(
                CandidateSession.invitation_id.in_(invitation_ids),
                CandidateSession.revoked_at.is_(None),
            )
            .values(revoked_at=_now(), revoked_reason=reason)
        )


def _close_live(db: Session, actor: Principal, case: BgvCase, reason: str) -> list[CaseInvitation]:
    """Revoke the case's live link(s) (manual or emailed) and end sessions opened from them."""
    live = list(
        db.execute(
            select(CaseInvitation).where(
                CaseInvitation.case_id == case.id,
                CaseInvitation.status.in_([s.value for s in LIVE_INVITATION_STATUSES]),
            )
        ).scalars()
    )
    _revoke_active_invitations(db, case, reason)
    for inv in live:
        inv.revoked_by = actor.user_id
    _end_sessions(db, [i.id for i in live], f"invitation_{reason}")
    db.flush()
    return live


def _create(
    db: Session, actor: Principal, case: BgvCase, ip: str | None, settings: Settings
) -> CaseInvitation:
    token = new_token()
    inv = CaseInvitation(
        id=uuid.uuid4(),
        organization_id=case.organization_id,
        case_id=case.id,
        candidate_id=case.candidate_id,
        token_hash=token_digest(token),
        sent_to_email=None,
        expires_at=_now() + timedelta(hours=settings.invitation_ttl_hours),
        created_by=actor.user_id,
        status=InvitationStatus.ACTIVE.value,
        delivery_status=DeliveryStatus.NOT_APPLICABLE.value,
        delivery_mode=MANUAL,
        reusable=True,
    )
    inv.token_ciphertext = _seal(settings, inv.id, token)
    db.add(inv)
    db.flush()
    _audit(
        db, actor, AuditAction.INVITATION_CREATED, case, ip,
        {"invitation_id": str(inv.id), "channel": MANUAL,
         "expires_at": inv.expires_at.isoformat()},
    )  # fmt: skip
    if case.status == CaseStatus.DRAFT.value:
        _transition(db, actor, case, CaseStatus.INVITED, ip)
    return inv


def generate_link(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None, settings: Settings
) -> InvitationLinkOut:
    """Return the case's ACTIVE manual link, or create one. Never creates a second live link."""
    case = _locked_case(db, actor, case_id, ip, "generate_invitation_link")
    current = _latest_invitation(db, case.id)
    if (
        current is not None
        and current.status == InvitationStatus.ACTIVE.value
        and current.expires_at > _now()
        and current.token_ciphertext is not None
    ):
        return _out(db, actor, case, settings)
    _require_generatable(db, case)
    expire_lapsed(db, case.id)
    superseded = _close_live(db, actor, case, "superseded")
    if superseded:
        _audit(
            db, actor, AuditAction.INVITATION_REVOKED, case, ip,
            {"invitation_ids": [str(i.id) for i in superseded], "reason": "superseded"},
        )  # fmt: skip
    _create(db, actor, case, ip, settings)
    return _out(db, actor, case, settings)


def regenerate_link(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None, settings: Settings
) -> InvitationLinkOut:
    """Revoke the current link (if any) and issue a new one. The old URL stops working."""
    case = _locked_case(db, actor, case_id, ip, "regenerate_invitation_link")
    _require_generatable(db, case)
    expire_lapsed(db, case.id)
    previous = _close_live(db, actor, case, "regenerated")
    inv = _create(db, actor, case, ip, settings)
    _audit(
        db, actor, AuditAction.INVITATION_REGENERATED, case, ip,
        {"invitation_id": str(inv.id),
         "previous_invitation_ids": [str(i.id) for i in previous]},
    )  # fmt: skip
    return _out(db, actor, case, settings)


def revoke_link(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None, settings: Settings
) -> InvitationLinkOut:
    case = _locked_case(db, actor, case_id, ip, "revoke_invitation_link")
    revoked = _close_live(db, actor, case, "revoked_by_staff")
    if not revoked:
        raise InvalidStateError("There is no active candidate link to revoke")
    _audit(
        db, actor, AuditAction.INVITATION_REVOKED, case, ip,
        {"invitation_ids": [str(i.id) for i in revoked], "reason": "revoked_by_staff"},
    )  # fmt: skip
    return _out(db, actor, case, settings)


# --- lifecycle hooks used by the candidate portal ----------------------------------------------


def expire_lapsed(db: Session, case_id: uuid.UUID) -> None:
    """Persist EXPIRED for live links past their expiry (expiry is time-based)."""
    for inv in db.execute(
        select(CaseInvitation).where(
            CaseInvitation.case_id == case_id,
            CaseInvitation.status.in_([s.value for s in LIVE_INVITATION_STATUSES]),
            CaseInvitation.expires_at <= _now(),
        )
    ).scalars():
        inv.status = InvitationStatus.EXPIRED.value
        inv.token_ciphertext = None
    db.flush()


def mark_used(db: Session, case_id: uuid.UUID) -> list[uuid.UUID]:
    """The candidate submitted: close the case's reusable link(s). Returns the invitation ids."""
    used = []
    for inv in db.execute(
        select(CaseInvitation).where(
            CaseInvitation.case_id == case_id,
            CaseInvitation.status == InvitationStatus.ACTIVE.value,
        )
    ).scalars():
        inv.status = InvitationStatus.USED.value
        inv.used_at = _now()
        inv.token_ciphertext = None
        used.append(inv.id)
    db.flush()
    return used
