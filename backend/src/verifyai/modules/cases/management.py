"""Preliminary BGV case management: create, requirements, assignment, invitation, cancellation.

Every state change goes through a named action here and is audited. There is no generic
"set status" operation, and no AI involvement in this module.

Authorization: tenant scope is enforced by RLS. Writes additionally require ``cases:manage``
and that the actor is an administrator, the case's assigned HR recruiter, or its creator.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from verifyai.core.config import Settings
from verifyai.core.errors import (
    AppError,
    InvalidStateError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableError,
)
from verifyai.core.notifications import NotificationDeliveryError, Notifier
from verifyai.core.pagination import decode_cursor, encode_cursor
from verifyai.core.security import new_token, token_digest
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.auth import CANDIDATE_ACCESS_STATUSES, revoke_case_sessions
from verifyai.modules.candidate_portal.models import ConsentRecord
from verifyai.modules.cases.codes import next_code
from verifyai.modules.cases.domain import (
    EVIDENCE_CATALOGUE,
    TERMINAL,
    CaseStatus,
    EvidenceType,
    InvalidTransitionError,
    check_transition,
)
from verifyai.modules.cases.invitation_email import invitation_message
from verifyai.modules.cases.management_schemas import (
    ActivityItem,
    AssignmentUpdate,
    CaseAction,
    CaseCandidate,
    CaseCreate,
    CaseDetail,
    CaseOptions,
    CasePage,
    CaseSummary,
    ConsentSummary,
    EmailMode,
    EvidenceRequirementOut,
    EvidenceTypeOut,
    InvitationOut,
    RequirementsUpdate,
    UserRef,
)
from verifyai.modules.cases.models import (
    LIVE_INVITATION_STATUSES,
    BgvCase,
    Candidate,
    CaseInvitation,
    DeliveryStatus,
    InvitationStatus,
    VerificationRequirement,
)
from verifyai.modules.identity.models import Organization, Role, User, UserRole
from verifyai.modules.identity.permissions import Permission, RoleCode
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations.models import ExternalCandidateMapping, Provider


def _now() -> datetime:
    return datetime.now(UTC)


class InvitationSendFailedError(AppError):
    """The invitation email was not accepted by the mail provider. The failed invitation is
    recorded (its link is never usable) and the case status is unchanged; HR can retry."""

    status_code, code, title = 502, "invitation_send_failed", "Invitation could not be sent"


# --- shared helpers --------------------------------------------------------------------------


def _audit(
    db: Session,
    actor: Principal,
    action: AuditAction,
    case: BgvCase,
    ip: str | None,
    details: dict[str, Any] | None = None,
    outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> None:
    audit.record(
        db,
        AuditEvent(
            action=action,
            outcome=outcome,
            actor_type=ActorType.USER,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="bgv_case",
            entity_id=str(case.id),
            case_id=case.id,
            ip_address=ip,
            details=details,
        ),
    )


def _get_case(db: Session, case_id: uuid.UUID) -> BgvCase:
    case = db.get(BgvCase, case_id)  # other tenants' rows are invisible under RLS -> 404
    if case is None:
        raise NotFoundError("Case not found")
    return case


def _can_manage(actor: Principal, case: BgvCase) -> bool:
    if Permission.CASES_MANAGE not in actor.permissions:
        return False
    if RoleCode.ADMIN.value in actor.roles:
        return True
    return actor.user_id in (case.assigned_hr_id, case.created_by)


def _require_manage(
    db: Session, actor: Principal, case: BgvCase, ip: str | None, attempted: str
) -> None:
    if _can_manage(actor, case):
        return
    _audit(
        db,
        actor,
        AuditAction.PERMISSION_DENIED,
        case,
        ip,
        {"attempted": attempted, "rule": "case_owner_or_admin"},
        AuditOutcome.DENIED,
    )
    db.commit()  # keep the denial audit even though the request fails
    raise PermissionDeniedError(
        "Only the case's assigned HR recruiter or an administrator can change this case"
    )


def _transition(
    db: Session, actor: Principal, case: BgvCase, target: CaseStatus, ip: str | None
) -> None:
    source = CaseStatus(case.status)
    try:
        check_transition(source, target, ActorType.USER.value)
    except InvalidTransitionError as exc:
        raise InvalidStateError(str(exc)) from exc
    case.status = target.value
    case.status_changed_at = _now()
    _audit(
        db, actor, AuditAction.CASE_STATUS_CHANGED, case, ip,
        {"from": source.value, "to": target.value},
    )  # fmt: skip


def _users_with_role(db: Session, role: RoleCode) -> list[UserRef]:
    rows = db.execute(
        select(User.id, User.full_name)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.code == role.value, User.status == "ACTIVE")
        .order_by(User.full_name)
    )
    return [UserRef(id=r.id, full_name=r.full_name) for r in rows]


def _require_role_holder(db: Session, user_id: uuid.UUID, role: RoleCode, field: str) -> None:
    if user_id not in {u.id for u in _users_with_role(db, role)}:
        raise UnprocessableError(
            f"{field} must be an active {role.value} user in your organization",
            extra={"field": field},
        )


def _required_types(db: Session, case_id: uuid.UUID) -> list[EvidenceType]:
    rows = db.execute(
        select(VerificationRequirement.document_type).where(
            VerificationRequirement.case_id == case_id, VerificationRequirement.is_required
        )
    ).scalars()
    return sorted(EvidenceType(r) for r in rows)


def _latest_invitation(db: Session, case_id: uuid.UUID) -> CaseInvitation | None:
    return db.execute(
        select(CaseInvitation)
        .where(CaseInvitation.case_id == case_id)
        .order_by(CaseInvitation.created_at.desc(), CaseInvitation.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _invitation_out(inv: CaseInvitation | None) -> InvitationOut:
    if inv is None:
        return InvitationOut(state="NOT_SENT")
    status = InvitationStatus(inv.status)
    if status in (InvitationStatus.SENT, InvitationStatus.ACTIVE) and inv.expires_at <= _now():
        status = InvitationStatus.EXPIRED  # expiry is time-based; persisted when the link is used
    return InvitationOut(
        state=status.value,
        sent_at=inv.sent_at,
        expires_at=inv.expires_at,
        sent_to=inv.sent_to_email,
        delivery_status=inv.delivery_status,
        delivery_mode=inv.delivery_mode,
    )


def _allowed_actions(actor: Principal, case: BgvCase, has_requirements: bool) -> list[CaseAction]:
    status = CaseStatus(case.status)
    if not _can_manage(actor, case) or status in TERMINAL:
        return []
    actions: list[CaseAction] = []
    if status == CaseStatus.DRAFT:
        actions.append("edit_requirements")
        if has_requirements:
            actions.append("invite")
    # A new single-use link can be sent while the candidate still has steps to complete
    # (e.g. their previous link was used and their session has ended).
    if status in CANDIDATE_ACCESS_STATUSES:
        actions.append("resend_invitation")
    actions += ["assign", "cancel"]
    return actions


def _summary_query() -> Any:
    hr, analyst = aliased(User), aliased(User)
    return (
        select(BgvCase, Candidate, hr, analyst)
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .outerjoin(hr, hr.id == BgvCase.assigned_hr_id)
        .outerjoin(analyst, analyst.id == BgvCase.assigned_analyst_id)
    )


def _ref(user: User | None) -> UserRef | None:
    return UserRef(id=user.id, full_name=user.full_name) if user else None


def _summary(case: BgvCase, cand: Candidate, hr: User | None, analyst: User | None) -> CaseSummary:
    return CaseSummary(
        id=case.id,
        case_reference=case.case_reference,
        status=CaseStatus(case.status),
        preliminary_outcome=case.preliminary_outcome,
        candidate_id=cand.id,
        candidate_code=cand.candidate_code,
        candidate_name=cand.full_name,
        assigned_hr=_ref(hr),
        assigned_analyst=_ref(analyst),
        due_date=case.due_date,
        created_at=case.created_at,
        status_changed_at=case.status_changed_at,
    )


def _consent_summary(db: Session, case_id: uuid.UUID) -> ConsentSummary | None:
    record = db.execute(
        select(ConsentRecord)
        .where(ConsentRecord.case_id == case_id)
        .order_by(ConsentRecord.given_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if record is None:
        return None
    return ConsentSummary(
        state="GIVEN" if record.state == "GIVEN" else "WITHDRAWN",
        notice_version=record.notice_version,
        purpose=record.purpose,
        given_at=record.given_at,
        withdrawn_at=record.withdrawn_at,
    )


def _zoho_employee_id(db: Session, candidate_id: uuid.UUID) -> str | None:
    return db.execute(
        select(ExternalCandidateMapping.external_employee_id).where(
            ExternalCandidateMapping.candidate_id == candidate_id,
            ExternalCandidateMapping.provider == Provider.ZOHO_PEOPLE.value,
        )
    ).scalar_one_or_none()


def _detail(db: Session, actor: Principal, case_id: uuid.UUID) -> CaseDetail:
    row = db.execute(_summary_query().where(BgvCase.id == case_id)).one_or_none()
    if row is None:
        raise NotFoundError("Case not found")
    case, cand, hr, analyst = row
    required = _required_types(db, case.id)
    return CaseDetail(
        **_summary(case, cand, hr, analyst).model_dump(),
        candidate=CaseCandidate.model_validate(cand, from_attributes=True).model_copy(
            update={"zoho_employee_id": _zoho_employee_id(db, cand.id)}
        ),
        required_evidence=[
            EvidenceRequirementOut(
                document_type=t, area=EVIDENCE_CATALOGUE[t][0], label=EVIDENCE_CATALOGUE[t][1]
            )
            for t in required
        ],
        invitation=_invitation_out(_latest_invitation(db, case.id)),
        cancellation_reason=case.cancellation_reason,
        cancelled_at=case.cancelled_at,
        consent=_consent_summary(db, case.id),
        information_completed_at=case.information_completed_at,
        submitted_at=case.submitted_at,
        allowed_actions=_allowed_actions(actor, case, bool(required)),
        version=case.version,
    )


def _apply_requirements(
    db: Session, actor: Principal, case: BgvCase, wanted: list[EvidenceType]
) -> tuple[list[str], list[str]]:
    existing = {
        r.document_type: r
        for r in db.execute(
            select(VerificationRequirement).where(VerificationRequirement.case_id == case.id)
        ).scalars()
    }
    added: list[str] = []
    removed: list[str] = []
    for etype in EvidenceType:
        want = etype in wanted
        row = existing.get(etype.value)
        if row is None:
            if want:
                db.add(
                    VerificationRequirement(
                        organization_id=case.organization_id,
                        case_id=case.id,
                        document_type=etype.value,
                        is_required=True,
                        updated_by=actor.user_id,
                    )
                )
                added.append(etype.value)
        elif row.is_required != want:
            row.is_required = want
            row.updated_by = actor.user_id
            row.updated_at = _now()
            (added if want else removed).append(etype.value)
    return added, removed


def _revoke_active_invitations(db: Session, case: BgvCase, reason: str) -> int:
    active = db.execute(
        select(CaseInvitation).where(
            CaseInvitation.case_id == case.id,
            CaseInvitation.status.in_([s.value for s in LIVE_INVITATION_STATUSES]),
        )
    ).scalars()
    count = 0
    for inv in active:
        inv.status = InvitationStatus.REVOKED.value
        inv.revoked_at = _now()
        inv.revoked_reason = reason
        inv.token_ciphertext = None  # a closed link is never shown again
        count += 1
    db.flush()  # the partial unique index allows one live invitation per case
    return count


def _valid_recipient(email: str | None) -> str:
    """The candidate's email must be present and syntactically valid before anything is sent."""
    if not email or not email.strip():
        raise UnprocessableError(
            "The candidate has no email address. Add one before sending the invitation.",
            extra={"field": "candidate.email", "reason": "candidate_email_missing"},
        )
    try:
        return str(validate_email(email.strip(), check_deliverability=False).normalized)
    except EmailNotValidError as exc:
        raise UnprocessableError(
            "The candidate's email address is not valid. Correct it before sending the invitation.",
            extra={"field": "candidate.email", "reason": "candidate_email_invalid"},
        ) from exc


# --- queries ---------------------------------------------------------------------------------


def case_options(db: Session, email_mode: EmailMode, invitation_ttl_hours: int) -> CaseOptions:
    return CaseOptions(
        email_mode=email_mode,
        invitation_ttl_hours=invitation_ttl_hours,
        evidence_types=[
            EvidenceTypeOut(document_type=t, area=area, label=label)
            for t, (area, label) in EVIDENCE_CATALOGUE.items()
        ],
        analysts=_users_with_role(db, RoleCode.BGV_ANALYST),
        hr_recruiters=_users_with_role(db, RoleCode.HR_RECRUITER),
    )


def list_cases(
    db: Session,
    actor: Principal,
    *,
    limit: int,
    cursor: str | None,
    status: CaseStatus | list[CaseStatus] | None,
    q: str | None,
    assigned_to_me: bool,
    outcome: list[str] | None = None,
) -> CasePage:
    stmt = _summary_query().order_by(BgvCase.created_at.desc(), BgvCase.id.desc()).limit(limit + 1)
    statuses = [status] if isinstance(status, CaseStatus) else list(status or [])
    if statuses:
        stmt = stmt.where(BgvCase.status.in_([s.value for s in statuses]))
    if outcome:
        # "NOT_STARTED" = no preliminary outcome yet.
        values = [o for o in outcome if o != "NOT_STARTED"]
        conds = [BgvCase.preliminary_outcome.in_(values)] if values else []
        if "NOT_STARTED" in outcome:
            conds.append(BgvCase.preliminary_outcome.is_(None))
        stmt = stmt.where(or_(*conds))
    if assigned_to_me:
        stmt = stmt.where(
            or_(
                BgvCase.assigned_hr_id == actor.user_id,
                BgvCase.assigned_analyst_id == actor.user_id,
            )
        )
    if q and q.strip():
        term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{term}%"
        stmt = stmt.where(
            or_(
                BgvCase.case_reference.ilike(like, escape="\\"),
                Candidate.full_name.ilike(like, escape="\\"),
                Candidate.candidate_code.ilike(like, escape="\\"),
            )
        )
    if cursor:
        created_raw, id_raw = decode_cursor(cursor)
        created, cid = datetime.fromisoformat(str(created_raw)), uuid.UUID(str(id_raw))
        stmt = stmt.where(
            or_(BgvCase.created_at < created, and_(BgvCase.created_at == created, BgvCase.id < cid))
        )
    rows = list(db.execute(stmt))
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1][0]
        next_cursor = encode_cursor([last.created_at.isoformat(), str(last.id)])
    return CasePage(items=[_summary(*r) for r in rows], next_cursor=next_cursor)


def get_case(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None) -> CaseDetail:
    detail = _detail(db, actor, case_id)
    case = _get_case(db, case_id)
    _audit(db, actor, AuditAction.CASE_VIEWED, case, ip)
    return detail


_VIEW_ACTIONS = frozenset(
    {
        AuditAction.CASE_VIEWED.value,
        AuditAction.DOCUMENT_LIST_VIEWED.value,
        AuditAction.CANDIDATE_SUBMISSION_VIEWED.value,
        AuditAction.ANALYSIS_VIEWED.value,
        AuditAction.AGENT_ANALYSIS_VIEWED.value,
        # Asking the assistant is like viewing: in the audit log, not on the case timeline.
        AuditAction.CHAT_STARTED.value,
        AuditAction.CHAT_ANSWERED.value,
        AuditAction.CHAT_ARCHIVED.value,
        AuditAction.CHAT_FEEDBACK.value,
        # Internal invitation steps: in the audit log, but the timeline shows the outcome
        # (sent / send failed / accepted / rejected) instead.
        AuditAction.INVITATION_CREATED.value,
        AuditAction.INVITATION_SEND_REQUESTED.value,
        AuditAction.INVITATION_OPENED.value,
    }
)


def case_activity(db: Session, case_id: uuid.UUID) -> list[ActivityItem]:
    _get_case(db, case_id)
    rows = db.execute(
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.case_id == case_id)
        .order_by(AuditLog.seq.desc())
        .limit(500)
    )
    logs = [(log, name) for log, name in rows if log.action not in _VIEW_ACTIONS]
    # One query for the roles of every staff actor on the timeline (same organization via RLS).
    staff_ids = {log.actor_id for log, _ in logs if log.actor_type == "USER" and log.actor_id}
    roles: dict[uuid.UUID, list[str]] = {}
    if staff_ids:
        for user_id, code in db.execute(
            select(UserRole.user_id, Role.code)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id.in_(staff_ids))
            .order_by(Role.code)
        ):
            roles.setdefault(user_id, []).append(code)
    return [
        ActivityItem(
            id=log.id,
            occurred_at=log.occurred_at,
            action=log.action,
            actor_type=log.actor_type,
            actor_name=name,
            actor_roles=roles.get(log.actor_id, [])
            if log.actor_type == "USER" and log.actor_id
            else [],
            outcome=log.outcome,
            details=log.details,
        )
        for log, name in logs  # view events stay in the audit log, not on the timeline
    ]


# --- commands --------------------------------------------------------------------------------


def create_case(db: Session, actor: Principal, body: CaseCreate, ip: str | None) -> CaseDetail:
    candidate = db.get(Candidate, body.candidate_id)
    if candidate is None:
        raise NotFoundError("Candidate not found")
    if body.due_date < date.today():
        raise UnprocessableError("Due date cannot be in the past", extra={"field": "due_date"})

    hr_id = body.assigned_hr_id
    if hr_id is None and RoleCode.HR_RECRUITER.value in actor.roles:
        hr_id = actor.user_id
    if hr_id is not None:
        _require_role_holder(db, hr_id, RoleCode.HR_RECRUITER, "assigned_hr_id")
    if body.assigned_analyst_id is not None:
        _require_role_holder(
            db, body.assigned_analyst_id, RoleCode.BGV_ANALYST, "assigned_analyst_id"
        )

    year = _now().year
    case = BgvCase(
        organization_id=actor.organization_id,
        candidate_id=candidate.id,
        case_reference=next_code(
            db, actor.organization_id, BgvCase.case_reference, BgvCase.organization_id,
            f"BGV-{year}-",
        ),
        status=CaseStatus.DRAFT.value,
        assigned_hr_id=hr_id,
        assigned_analyst_id=body.assigned_analyst_id,
        due_date=body.due_date,
        created_by=actor.user_id,
    )  # fmt: skip
    db.add(case)
    db.flush()
    added, _ = _apply_requirements(db, actor, case, body.required_evidence)
    db.flush()
    _audit(
        db, actor, AuditAction.CASE_CREATED, case, ip,
        {
            "case_reference": case.case_reference,
            "candidate_code": candidate.candidate_code,
            "due_date": case.due_date.isoformat() if case.due_date else None,
            # Same workflow for every candidate; the source is recorded for traceability.
            "candidate_source": (
                Provider.ZOHO_PEOPLE.value if _zoho_employee_id(db, candidate.id) else "VERIFYAI"
            ),
        },
    )  # fmt: skip
    _audit(db, actor, AuditAction.CASE_REQUIREMENTS_SET, case, ip, {"added": added, "removed": []})
    if hr_id or body.assigned_analyst_id:
        _audit(
            db, actor, AuditAction.CASE_ASSIGNED, case, ip,
            {
                "assigned_hr_id": str(hr_id) if hr_id else None,
                "assigned_analyst_id": (
                    str(body.assigned_analyst_id) if body.assigned_analyst_id else None
                ),
            },
        )  # fmt: skip
    return _detail(db, actor, case.id)


def set_requirements(
    db: Session, actor: Principal, case_id: uuid.UUID, body: RequirementsUpdate, ip: str | None
) -> CaseDetail:
    case = _get_case(db, case_id)
    _require_manage(db, actor, case, ip, "edit_requirements")
    if case.status != CaseStatus.DRAFT.value:
        raise InvalidStateError(
            "Required evidence can only be changed before the invitation is sent"
        )
    added, removed = _apply_requirements(db, actor, case, body.required_evidence)
    db.flush()
    if added or removed:
        _audit(
            db, actor, AuditAction.CASE_REQUIREMENTS_SET, case, ip,
            {"added": added, "removed": removed},
        )  # fmt: skip
    return _detail(db, actor, case.id)


def assign(
    db: Session, actor: Principal, case_id: uuid.UUID, body: AssignmentUpdate, ip: str | None
) -> CaseDetail:
    case = _get_case(db, case_id)
    _require_manage(db, actor, case, ip, "assign")
    if CaseStatus(case.status) in TERMINAL:
        raise InvalidStateError("Closed cases cannot be reassigned")
    changes: dict[str, Any] = {}
    if "assigned_analyst_id" in body.model_fields_set:
        if body.assigned_analyst_id is not None:
            _require_role_holder(
                db, body.assigned_analyst_id, RoleCode.BGV_ANALYST, "assigned_analyst_id"
            )
        if body.assigned_analyst_id != case.assigned_analyst_id:
            changes["assigned_analyst_id"] = {
                "from": str(case.assigned_analyst_id) if case.assigned_analyst_id else None,
                "to": str(body.assigned_analyst_id) if body.assigned_analyst_id else None,
            }
            case.assigned_analyst_id = body.assigned_analyst_id
    if "assigned_hr_id" in body.model_fields_set:
        if body.assigned_hr_id is None:
            raise UnprocessableError("A case must keep an assigned HR recruiter")
        _require_role_holder(db, body.assigned_hr_id, RoleCode.HR_RECRUITER, "assigned_hr_id")
        if body.assigned_hr_id != case.assigned_hr_id:
            changes["assigned_hr_id"] = {
                "from": str(case.assigned_hr_id) if case.assigned_hr_id else None,
                "to": str(body.assigned_hr_id),
            }
            case.assigned_hr_id = body.assigned_hr_id
    if changes:
        db.flush()
        _audit(db, actor, AuditAction.CASE_ASSIGNED, case, ip, changes)
    return _detail(db, actor, case.id)


def invite(
    db: Session,
    actor: Principal,
    case_id: uuid.UUID,
    ip: str | None,
    settings: Settings,
    notifier: Notifier,
) -> CaseDetail:
    """Create a new single-use invitation and email it to the candidate.

    The case only moves to INVITED when the email adapter confirms the message. On failure the
    invitation is kept as SEND_FAILED (its link can never be used), the failure is audited and
    committed, the case status is unchanged, and the caller gets ``InvitationSendFailedError``.
    """
    case = _get_case(db, case_id)
    _require_manage(db, actor, case, ip, "invite")
    # Serialise invitations per case: concurrent clicks cannot create two live links.
    db.refresh(case, with_for_update=True)
    status = CaseStatus(case.status)
    if status != CaseStatus.DRAFT and status not in CANDIDATE_ACCESS_STATUSES:
        raise InvalidStateError(
            "Invitation links can only be sent while the candidate still has steps to complete"
        )
    if not _required_types(db, case.id):
        raise InvalidStateError("Select the required evidence before inviting the candidate")
    candidate = db.get(Candidate, case.candidate_id)
    org = db.get(Organization, case.organization_id)
    assert candidate is not None and org is not None
    recipient = _valid_recipient(candidate.email)

    previous = _latest_invitation(db, case.id)
    revoked = _revoke_active_invitations(db, case, "superseded")
    if revoked:
        _audit(
            db, actor, AuditAction.CASE_INVITATION_REVOKED, case, ip,
            {"count": revoked, "reason": "superseded"},
        )  # fmt: skip

    token = new_token()
    invitation = CaseInvitation(
        organization_id=case.organization_id,
        case_id=case.id,
        candidate_id=candidate.id,
        token_hash=token_digest(token),
        sent_to_email=recipient,
        expires_at=_now() + timedelta(hours=settings.invitation_ttl_hours),
        created_by=actor.user_id,
        status=InvitationStatus.CREATED.value,
        delivery_status=DeliveryStatus.PENDING.value,
    )
    db.add(invitation)
    db.flush()
    ref = {"invitation_id": str(invitation.id)}
    _audit(
        db, actor, AuditAction.INVITATION_CREATED, case, ip,
        {**ref, "expires_at": invitation.expires_at.isoformat()},
    )  # fmt: skip
    invitation.status = InvitationStatus.SEND_PENDING.value
    _audit(
        db, actor, AuditAction.INVITATION_SEND_REQUESTED, case, ip,
        {**ref, "email_mode": notifier.mode},
    )  # fmt: skip
    db.flush()

    link = f"{settings.public_app_url.rstrip('/')}/candidate/invitation/{token}"
    message = invitation_message(
        to=recipient, candidate_name=candidate.full_name, organization_name=org.name,
        link=link, expires_at=invitation.expires_at,
    )  # fmt: skip
    try:
        receipt = notifier.send(message)
    except NotificationDeliveryError as exc:
        invitation.status = InvitationStatus.SEND_FAILED.value
        invitation.delivery_status = DeliveryStatus.FAILED.value
        invitation.delivery_mode = notifier.mode
        invitation.failure_code = exc.reason[:64]
        _audit(
            db, actor, AuditAction.INVITATION_SEND_FAILED, case, ip,
            {**ref, "failure_code": invitation.failure_code},
            outcome=AuditOutcome.FAILURE,
        )  # fmt: skip
        db.commit()  # keep the failure record although the request fails
        raise InvitationSendFailedError(
            "Invitation could not be sent. The email provider did not accept the message. "
            "The case status was not changed; you can retry."
        ) from exc

    invitation.status = InvitationStatus.SENT.value
    invitation.sent_at = _now()
    invitation.delivery_mode = receipt.mode
    invitation.provider = receipt.provider[:32]
    invitation.provider_message_id = receipt.message_id[:256]
    invitation.delivery_status = (
        DeliveryStatus.ACCEPTED_BY_PROVIDER.value
        if receipt.mode == "PROVIDER"
        else DeliveryStatus.CAPTURED_DEV.value
    )
    if status == CaseStatus.DRAFT:
        _transition(db, actor, case, CaseStatus.INVITED, ip)
    _audit(
        db, actor,
        AuditAction.INVITATION_RESENT if previous is not None else AuditAction.INVITATION_SENT,
        case, ip,
        {
            **ref,
            "email_mode": receipt.mode,
            "delivery_status": invitation.delivery_status,
            "provider": invitation.provider,
            "expires_at": invitation.expires_at.isoformat(),
            "retry_after_failure": previous is not None
            and previous.status == InvitationStatus.SEND_FAILED.value,
        },
    )  # fmt: skip
    return _detail(db, actor, case.id)


def cancel(
    db: Session, actor: Principal, case_id: uuid.UUID, reason: str, ip: str | None
) -> CaseDetail:
    case = _get_case(db, case_id)
    _require_manage(db, actor, case, ip, "cancel")
    _transition(db, actor, case, CaseStatus.CANCELLED, ip)
    case.cancelled_at = case.status_changed_at
    case.cancellation_reason = reason
    revoked = _revoke_active_invitations(db, case, "case_cancelled")
    sessions = revoke_case_sessions(db, case.id, "case_cancelled")
    db.flush()
    _audit(
        db, actor, AuditAction.CASE_CANCELLED, case, ip,
        {"reason": reason, "invitations_revoked": revoked, "candidate_sessions_revoked": sessions},
    )  # fmt: skip
    return _detail(db, actor, case.id)
