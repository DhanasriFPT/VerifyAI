"""Human review of discrepancies: AI explanations, clarification with the candidate, resolutions.

Rules
* The comparison engine's discrepancies (latest run) are the subject of review; AI only explains
  them and never resolves, scores or decides anything.
* Acting (explain, resolve, request clarification) requires ``reviews:manage`` and being the
  case's assigned analyst or an administrator, while the case is in PRELIMINARY_REVIEW or
  ANALYST_REVIEW. The first human decision moves the case to ANALYST_REVIEW.
* Messages to the candidate and resolution notes must pass the product language policy.
* Resolutions are append-only and versioned (optimistic lock on the number of decisions).
* The candidate answers a clarification through a new single-use link: they may add evidence
  (malware-scanned, stored as immutable document versions) and must send a response, which
  moves the case to ANALYST_REVIEW. Additional evidence is reviewed by people; it is not fed
  into the comparison engine.
* Audit details hold ids, codes and counts - never message, note or response text.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.ai.gateway import AIGateway
from verifyai.ai.language_policy import find_violations
from verifyai.core.config import Settings
from verifyai.core.errors import (
    ConflictError,
    InvalidStateError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableError,
)
from verifyai.core.notifications import Notifier, OutboundMessage
from verifyai.core.security import new_token, token_digest
from verifyai.modules.agents.history import agent_links, decision_links
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.auth import (
    CandidatePrincipal,
    candidate_event,
    transition_as_candidate,
)
from verifyai.modules.candidate_portal.schemas import DocumentFields
from verifyai.modules.candidate_portal.service import ConsentRequiredError, active_consent
from verifyai.modules.cases.domain import (
    EVIDENCE_CATALOGUE,
    CaseStatus,
    EvidenceType,
    InvalidTransitionError,
    PreliminaryOutcome,
    check_transition,
)
from verifyai.modules.cases.models import (
    LIVE_INVITATION_STATUSES,
    BgvCase,
    Candidate,
    CaseInvitation,
    DeliveryStatus,
    InvitationStatus,
)
from verifyai.modules.discrepancies.explanations import ExplainItem, explain, item_from_evidence
from verifyai.modules.discrepancies.models import ComparisonRun, Discrepancy
from verifyai.modules.discrepancies.review_domain import (
    NOTE_LABELS,
    RESOLUTION_LABELS,
    NoteKind,
    ReportStatus,
    ResolutionType,
    ReviewedItem,
    ReviewState,
    finding_decision,
    review_state,
    reviewed_outcome,
)
from verifyai.modules.discrepancies.review_models import (
    ClarificationAttachment,
    ClarificationRequest,
    ClarificationResponse,
    DiscrepancyExplanation,
    DiscrepancyResolution,
    DiscrepancyReviewNote,
    PreliminaryReport,
    ReportApproval,
)
from verifyai.modules.discrepancies.review_schemas import (
    AttachmentOut,
    CandidateClarificationOut,
    ClarificationIn,
    ClarificationOut,
    DiscrepancyReviewOut,
    ExplanationOut,
    ExplanationsGenerated,
    ReportBrief,
    ResolutionIn,
    ResolutionOut,
    ReviewNoteIn,
    ReviewNoteOut,
    ReviewWorkspace,
)
from verifyai.modules.discrepancies.rules import Impact
from verifyai.modules.documents import service as docs
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.documents.scanning import MalwareScanner
from verifyai.modules.documents.storage import DocumentStorage
from verifyai.modules.identity.models import Organization, User
from verifyai.modules.identity.permissions import RoleCode
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.service import _case, can_review

ACTIVE_REVIEW = frozenset({CaseStatus.PRELIMINARY_REVIEW, CaseStatus.ANALYST_REVIEW})
MIN_TEXT = 10


def _now() -> datetime:
    return datetime.now(UTC)


def _event(
    actor: Principal, action: AuditAction, case_id: uuid.UUID, ip: str | None,
    details: dict[str, Any] | None = None, *, entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None, outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> AuditEvent:  # fmt: skip
    return AuditEvent(
        action=action, outcome=outcome, actor_type=ActorType.USER,
        organization_id=actor.organization_id, actor_id=actor.user_id, entity_type=entity_type,
        entity_id=str(entity_id or case_id), case_id=case_id, ip_address=ip, details=details,
    )  # fmt: skip


def require_actor(
    db: Session, actor: Principal, case: BgvCase, ip: str | None, attempted: str
) -> None:
    if can_review(actor, case):
        return
    audit.record(
        db,
        _event(actor, AuditAction.PERMISSION_DENIED, case.id, ip,
               {"attempted": attempted, "rule": "assigned_analyst_or_admin"},
               outcome=AuditOutcome.DENIED),
    )  # fmt: skip
    db.commit()  # keep the denial audit although the request fails
    raise PermissionDeniedError(
        "Only the case's assigned analyst or an administrator can review discrepancies"
    )


def require_active_review(case: BgvCase, what: str) -> None:
    if CaseStatus(case.status) not in ACTIVE_REVIEW:
        raise InvalidStateError(f"{what} is only possible during preliminary or analyst review.")


def transition(
    db: Session, actor: Principal, case: BgvCase, target: CaseStatus, ip: str | None,
    reason: str,
) -> None:  # fmt: skip
    source = CaseStatus(case.status)
    try:
        check_transition(source, target, ActorType.USER.value)
    except InvalidTransitionError as exc:
        raise InvalidStateError(str(exc)) from exc
    case.status = target.value
    case.status_changed_at = _now()
    audit.record(
        db,
        _event(actor, AuditAction.CASE_STATUS_CHANGED, case.id, ip,
               {"from": source.value, "to": target.value, "reason": reason}),
    )  # fmt: skip


def ensure_analyst_review(db: Session, actor: Principal, case: BgvCase, ip: str | None) -> None:
    """The first human review action on a compared case starts analyst review."""
    if case.status == CaseStatus.PRELIMINARY_REVIEW.value:
        transition(db, actor, case, CaseStatus.ANALYST_REVIEW, ip, "analyst_review_started")


def latest_run(db: Session, case_id: uuid.UUID) -> ComparisonRun | None:
    return db.execute(
        select(ComparisonRun)
        .where(ComparisonRun.case_id == case_id)
        .order_by(ComparisonRun.run_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def run_discrepancies(db: Session, run_id: uuid.UUID) -> list[Discrepancy]:
    return list(
        db.execute(
            select(Discrepancy).where(Discrepancy.run_id == run_id).order_by(Discrepancy.position)
        ).scalars()
    )


def _names(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).tuples().all())


def _policy_text(value: str | None, field: str, label: str) -> str:
    if value is None or len(value) < MIN_TEXT:
        raise UnprocessableError(
            f"{label} must be at least {MIN_TEXT} characters.", extra={"field": field}
        )
    if find_violations(value):
        raise UnprocessableError(
            f"{label} must use neutral wording. Describe what differs; do not state or imply "
            "wrongdoing, dishonesty, document authenticity, pass/fail, rejection or hiring "
            "decisions.",
            extra={"field": field},
        )
    return value


# --- resolutions ----------------------------------------------------------------------------------


def resolutions_by_discrepancy(
    db: Session, discrepancy_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[DiscrepancyResolution]]:
    out: dict[uuid.UUID, list[DiscrepancyResolution]] = defaultdict(list)
    if discrepancy_ids:
        for r in db.execute(
            select(DiscrepancyResolution)
            .where(DiscrepancyResolution.discrepancy_id.in_(discrepancy_ids))
            .order_by(DiscrepancyResolution.version_no.desc())
        ).scalars():
            out[r.discrepancy_id].append(r)
    return out


def _resolution_out(r: DiscrepancyResolution, names: dict[uuid.UUID, str]) -> ResolutionOut:
    rt = ResolutionType(r.resolution)
    return ResolutionOut(
        id=r.id, version_no=r.version_no, resolution=rt, label=RESOLUTION_LABELS[rt],
        finding_decision=finding_decision(rt), note=r.note,
        resolved_by_name=names.get(r.resolved_by), created_at=r.created_at,
    )  # fmt: skip


# --- comments and escalations ---------------------------------------------------------------------


def notes_by_discrepancy(
    db: Session, discrepancy_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[DiscrepancyReviewNote]]:
    out: dict[uuid.UUID, list[DiscrepancyReviewNote]] = defaultdict(list)
    if discrepancy_ids:
        for n in db.execute(
            select(DiscrepancyReviewNote)
            .where(DiscrepancyReviewNote.discrepancy_id.in_(discrepancy_ids))
            .order_by(DiscrepancyReviewNote.created_at.desc(), DiscrepancyReviewNote.id)
        ).scalars():
            out[n.discrepancy_id].append(n)
    return out


def is_escalated(notes: list[DiscrepancyReviewNote], decisions: int) -> bool:
    """Pending while no decision was recorded after the escalation was raised."""
    return any(
        n.kind == NoteKind.ESCALATION.value and n.resolution_version == decisions for n in notes
    )


def _is_admin(actor: Principal) -> bool:
    return RoleCode.ADMIN.value in actor.roles


def _note_out(n: DiscrepancyReviewNote, names: dict[uuid.UUID, str]) -> ReviewNoteOut:
    kind = NoteKind(n.kind)
    return ReviewNoteOut(
        id=n.id, kind=kind, label=NOTE_LABELS[kind], note=n.note,
        created_by_name=names.get(n.created_by), created_at=n.created_at,
    )  # fmt: skip


def _current_discrepancy(
    db: Session, case: BgvCase, discrepancy_id: uuid.UUID
) -> tuple[ComparisonRun, Discrepancy]:
    run = latest_run(db, case.id)
    d = db.get(Discrepancy, discrepancy_id)
    if d is None or d.case_id != case.id:
        raise NotFoundError("Discrepancy not found")
    if run is None or d.run_id != run.id:
        raise ConflictError("This discrepancy belongs to an earlier comparison run. Reload.")
    return run, d


def add_note(
    db: Session, actor: Principal, case_id: uuid.UUID, discrepancy_id: uuid.UUID,
    body: ReviewNoteIn, ip: str | None,
) -> DiscrepancyReviewOut:  # fmt: skip
    """An internal comment, or an escalation that leaves the decision to an administrator."""
    case = _case(db, case_id, lock=True)
    attempted = "escalate_discrepancy" if body.kind == NoteKind.ESCALATION else "comment"
    require_actor(db, actor, case, ip, attempted)
    require_active_review(case, "Commenting on or escalating a discrepancy")
    run, d = _current_discrepancy(db, case, discrepancy_id)
    note = _policy_text(body.note, "note", "The note")
    if note is None or len(note) < MIN_TEXT:
        raise UnprocessableError(
            f"Write a note of at least {MIN_TEXT} characters.", extra={"field": "note"}
        )
    decisions = len(resolutions_by_discrepancy(db, [d.id])[d.id])
    if body.kind == NoteKind.ESCALATION and is_escalated(
        notes_by_discrepancy(db, [d.id])[d.id], decisions
    ):
        raise ConflictError("This discrepancy is already escalated and waits for a decision.")
    ensure_analyst_review(db, actor, case, ip)
    row = DiscrepancyReviewNote(
        organization_id=case.organization_id, case_id=case.id, discrepancy_id=d.id,
        kind=body.kind.value, note=note, resolution_version=decisions, created_by=actor.user_id,
    )  # fmt: skip
    db.add(row)
    db.flush()
    action = (
        AuditAction.DISCREPANCY_ESCALATED
        if body.kind == NoteKind.ESCALATION
        else AuditAction.DISCREPANCY_COMMENTED
    )
    # The note text stays out of the audit trail (it may describe personal details).
    audit.record(
        db,
        _event(actor, action, case.id, ip,
               {"discrepancy_id": str(d.id), "code": d.code, "note_id": str(row.id),
                "note_length": len(note), **agent_links(db, [d.id])},
               entity_type="discrepancy", entity_id=d.id),
    )  # fmt: skip
    return _workspace_items(db, actor, case, run, [d])[0]


def _requests_by_discrepancy(
    requests: list[ClarificationRequest],
) -> dict[uuid.UUID, list[ClarificationRequest]]:
    out: dict[uuid.UUID, list[ClarificationRequest]] = defaultdict(list)
    for req in requests:
        for d in req.discrepancy_ids:
            out[uuid.UUID(d)].append(req)
    return out


def resolve(
    db: Session, actor: Principal, case_id: uuid.UUID, discrepancy_id: uuid.UUID,
    body: ResolutionIn, ip: str | None,
) -> DiscrepancyReviewOut:  # fmt: skip
    case = _case(db, case_id, lock=True)
    require_actor(db, actor, case, ip, "resolve_discrepancy")
    require_active_review(case, "Resolving a discrepancy")
    run, d = _current_discrepancy(db, case, discrepancy_id)
    note = _policy_text(body.note, "note", "The note")
    history = resolutions_by_discrepancy(db, [d.id])[d.id]
    if body.expected_version != len(history):
        raise ConflictError("This discrepancy was updated by someone else. Reload and try again.")
    escalated = is_escalated(notes_by_discrepancy(db, [d.id])[d.id], len(history))
    if escalated and not _is_admin(actor):
        audit.record(
            db,
            _event(actor, AuditAction.PERMISSION_DENIED, case.id, ip,
                   {"attempted": "resolve_discrepancy", "rule": "escalated_requires_admin",
                    "discrepancy_id": str(d.id)},
                   outcome=AuditOutcome.DENIED),
        )  # fmt: skip
        db.commit()  # keep the denial audit although the request fails
        raise PermissionDeniedError(
            "This discrepancy was escalated. An administrator records the decision."
        )
    if body.resolution == ResolutionType.ADDITIONAL_EVIDENCE_RECEIVED and not _has_attachment(
        db, case.id, d.id
    ):
        raise UnprocessableError(
            "No additional evidence was received for this discrepancy. Request clarification "
            "first, or choose another resolution.",
            extra={"field": "resolution"},
        )
    ensure_analyst_review(db, actor, case, ip)
    previous = history[0] if history else None
    row = DiscrepancyResolution(
        organization_id=case.organization_id, case_id=case.id, discrepancy_id=d.id,
        version_no=len(history) + 1, supersedes_id=previous.id if previous else None,
        resolution=body.resolution.value, note=note, resolved_by=actor.user_id,
    )  # fmt: skip
    db.add(row)
    db.flush()
    audit.record(
        db,
        _event(actor, AuditAction.DISCREPANCY_RESOLVED, case.id, ip,
               {"discrepancy_id": str(d.id), "code": d.code, "resolution": body.resolution.value,
                "finding_decision": finding_decision(body.resolution).value,
                "version_no": row.version_no,
                "previous": previous.resolution if previous else None,
                "cleared_escalation": escalated,
                **decision_links(db, d.id, finding_decision(body.resolution))},
               entity_type="discrepancy", entity_id=d.id),
    )  # fmt: skip
    return _workspace_items(db, actor, case, run, [d])[0]


def _has_attachment(db: Session, case_id: uuid.UUID, discrepancy_id: uuid.UUID) -> bool:
    reqs = db.execute(
        select(ClarificationRequest).where(ClarificationRequest.case_id == case_id)
    ).scalars()
    req_ids = [r.id for r in reqs if str(discrepancy_id) in r.discrepancy_ids]
    if not req_ids:
        return False
    return (
        db.execute(
            select(func.count())
            .select_from(ClarificationAttachment)
            .where(ClarificationAttachment.request_id.in_(req_ids))
        ).scalar_one()
        > 0
    )


# --- explanations ---------------------------------------------------------------------------------


def section_key_for(d: Discrepancy) -> str | None:
    if d.subject_type == "PROFILE":
        return "identity"
    if d.subject_type in ("EMPLOYMENT", "EDUCATION") and d.subject_id:
        return f"{d.subject_type.lower()}:{d.subject_id}"
    return None


def generate_explanations(
    db: Session, actor: Principal, case_id: uuid.UUID, gateway: AIGateway, ip: str | None
) -> ExplanationsGenerated:
    case = _case(db, case_id, lock=True)
    require_actor(db, actor, case, ip, "generate_explanations")
    require_active_review(case, "Generating explanations")
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError("The candidate's consent is not active.")
    run = latest_run(db, case.id)
    if run is None:
        raise InvalidStateError("Run the comparison first.")
    items = run_discrepancies(db, run.id)
    generated = fallbacks = 0
    by_section: dict[str, list[ExplainItem]] = defaultdict(list)

    def store(scope: str, text_items: list[ExplainItem], *, discrepancy: Discrepancy | None,
              section: str | None) -> None:  # fmt: skip
        nonlocal generated, fallbacks
        e = explain(gateway, text_items, scope)
        db.add(
            DiscrepancyExplanation(
                organization_id=case.organization_id, case_id=case.id, run_id=run.id,
                scope=scope, discrepancy_id=discrepancy.id if discrepancy else None,
                section_key=section, text=e.text, source=e.source, provider=e.provider,
                model_id=e.model_id, prompt_version=e.prompt_version,
                input_sha256=e.input_sha256, fallback_reason=e.fallback_reason,
                generated_by=actor.user_id,
            )
        )  # fmt: skip
        generated += 1
        fallbacks += e.source == "TEMPLATE"

    for d in items:
        item = item_from_evidence(d.code, d.field_name, d.evidence)
        store("DISCREPANCY", [item], discrepancy=d, section=section_key_for(d))
        key = section_key_for(d)
        if key:
            by_section[key].append(item)
    for key, section_items in by_section.items():
        store("SECTION", section_items, discrepancy=None, section=key)
    db.flush()
    audit.record(
        db,
        _event(actor, AuditAction.EXPLANATIONS_GENERATED, case.id, ip,
               {"run_id": str(run.id), "generated": generated, "template_fallbacks": fallbacks}),
    )  # fmt: skip
    return ExplanationsGenerated(generated=generated, template_fallbacks=fallbacks)


def latest_explanations(
    db: Session, run_id: uuid.UUID
) -> tuple[dict[uuid.UUID, DiscrepancyExplanation], dict[str, DiscrepancyExplanation]]:
    per_d: dict[uuid.UUID, DiscrepancyExplanation] = {}
    per_s: dict[str, DiscrepancyExplanation] = {}
    rows = db.execute(
        select(DiscrepancyExplanation)
        .where(DiscrepancyExplanation.run_id == run_id)
        .order_by(DiscrepancyExplanation.created_at, DiscrepancyExplanation.id)
    ).scalars()
    for e in rows:  # later rows replace earlier ones
        if e.scope == "DISCREPANCY" and e.discrepancy_id:
            per_d[e.discrepancy_id] = e
        elif e.section_key:
            per_s[e.section_key] = e
    return per_d, per_s


def explanation_out(e: DiscrepancyExplanation) -> ExplanationOut:
    return ExplanationOut(
        text=e.text, source=e.source, provider=e.provider, model_id=e.model_id,
        prompt_version=e.prompt_version, fallback_reason=e.fallback_reason,
        created_at=e.created_at,
    )  # fmt: skip


# --- clarification (staff) ------------------------------------------------------------------------


def case_requests(db: Session, case_id: uuid.UUID) -> list[ClarificationRequest]:
    return list(
        db.execute(
            select(ClarificationRequest)
            .where(ClarificationRequest.case_id == case_id)
            .order_by(ClarificationRequest.created_at)
        ).scalars()
    )


def _responses(db: Session, req_ids: list[uuid.UUID]) -> dict[uuid.UUID, ClarificationResponse]:
    if not req_ids:
        return {}
    return {
        r.request_id: r
        for r in db.execute(
            select(ClarificationResponse).where(ClarificationResponse.request_id.in_(req_ids))
        ).scalars()
    }


def _attachments(db: Session, req_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[AttachmentOut]]:
    out: dict[uuid.UUID, list[AttachmentOut]] = defaultdict(list)
    if not req_ids:
        return out
    rows = db.execute(
        select(ClarificationAttachment, CandidateDocument)
        .join(CandidateDocument, CandidateDocument.id == ClarificationAttachment.document_id)
        .where(ClarificationAttachment.request_id.in_(req_ids))
        .order_by(ClarificationAttachment.created_at)
    ).all()
    for att, doc in rows:
        version = db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_no.desc())
            .limit(1)
        ).scalar_one()
        et = EvidenceType(doc.document_type)
        out[att.request_id].append(
            AttachmentOut(
                document_id=doc.id, document_type=et, label=EVIDENCE_CATALOGUE[et][1],
                original_filename=version.original_filename, version_id=version.id,
                uploaded_at=version.uploaded_at,
            )
        )  # fmt: skip
    return out


def clarifications_out(db: Session, case_id: uuid.UUID) -> list[ClarificationOut]:
    reqs = case_requests(db, case_id)
    ids = [r.id for r in reqs]
    responses, attachments = _responses(db, ids), _attachments(db, ids)
    names = _names(db, {r.requested_by for r in reqs})
    out = []
    for r in reqs:
        resp = responses.get(r.id)
        out.append(
            ClarificationOut(
                id=r.id, discrepancy_ids=[uuid.UUID(x) for x in r.discrepancy_ids],
                message=r.message, requested_by_name=names.get(r.requested_by),
                created_at=r.created_at, status="RESPONDED" if resp else "OPEN",
                response_text=resp.response_text if resp else None,
                responded_at=resp.created_at if resp else None,
                attachments=attachments.get(r.id, []),
            )
        )  # fmt: skip
    return out


def request_clarification(
    db: Session, actor: Principal, case_id: uuid.UUID, body: ClarificationIn, ip: str | None,
    settings: Settings, notifier: Notifier,
) -> list[ClarificationOut]:  # fmt: skip
    case = _case(db, case_id, lock=True)
    require_actor(db, actor, case, ip, "request_clarification")
    require_active_review(case, "Requesting clarification")
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError("The candidate's consent is not active.")
    message = _policy_text(body.message, "message", "The message to the candidate")
    run = latest_run(db, case.id)
    if run is None:
        raise InvalidStateError("Run the comparison first.")
    current = {d.id: d for d in run_discrepancies(db, run.id)}
    wanted = list(dict.fromkeys(body.discrepancy_ids))
    if any(i not in current for i in wanted):
        raise UnprocessableError(
            "Select discrepancies from the current comparison run.",
            extra={"field": "discrepancy_ids"},
        )
    history = resolutions_by_discrepancy(db, wanted)
    if any(
        history[i]
        and review_state(ResolutionType(history[i][0].resolution)) == ReviewState.RESOLVED
        for i in wanted
    ):
        raise UnprocessableError(
            "Resolved discrepancies cannot be included in a clarification request.",
            extra={"field": "discrepancy_ids"},
        )
    candidate = db.get(Candidate, case.candidate_id)
    org = db.get(Organization, case.organization_id)
    assert candidate is not None and org is not None

    transition(db, actor, case, CaseStatus.CLARIFICATION_REQUIRED, ip, "clarification_requested")
    for inv in db.execute(
        select(CaseInvitation).where(
            CaseInvitation.case_id == case.id,
            CaseInvitation.status.in_([s.value for s in LIVE_INVITATION_STATUSES]),
        )
    ).scalars():
        inv.revoked_at, inv.revoked_reason = _now(), "superseded"
        inv.status = InvitationStatus.REVOKED.value
    db.flush()  # one live invitation per case (partial unique index)
    token = new_token()
    invitation = CaseInvitation(
        organization_id=case.organization_id, case_id=case.id, candidate_id=candidate.id,
        token_hash=token_digest(token), sent_to_email=candidate.email,
        expires_at=_now() + timedelta(hours=settings.invitation_ttl_hours),
        created_by=actor.user_id, status=InvitationStatus.SEND_PENDING.value,
        delivery_status=DeliveryStatus.PENDING.value,
    )  # fmt: skip
    db.add(invitation)
    db.flush()
    req = ClarificationRequest(
        organization_id=case.organization_id, case_id=case.id, run_id=run.id,
        discrepancy_ids=[str(i) for i in wanted], message=message, invitation_id=invitation.id,
        requested_by=actor.user_id,
    )  # fmt: skip
    db.add(req)
    db.flush()
    audit.record(
        db,
        _event(actor, AuditAction.CLARIFICATION_REQUESTED, case.id, ip,
               {"request_id": str(req.id), "discrepancies": len(wanted),
                "codes": sorted({current[i].code for i in wanted}),
                "invitation_id": str(invitation.id),
                "expires_at": invitation.expires_at.isoformat(),
                **agent_links(db, wanted)},
               entity_type="clarification_request", entity_id=req.id),
    )  # fmt: skip
    link = f"{settings.public_app_url.rstrip('/')}/candidate/invitation/{token}"
    # A failed send raises and rolls the whole request back (no clarification without a link).
    receipt = notifier.send(
        OutboundMessage(
            kind="clarification_request",
            to=candidate.email,
            subject=f"{org.name}: clarification requested ({case.case_reference})",
            body=(
                f"Hello {candidate.full_name},\n\n"
                f"{org.name} has a question about the information you provided for your "
                f"preliminary background verification (reference {case.case_reference}). "
                "This is a routine part of the review and is not a decision.\n\n"
                f"Open your secure link to read the question and reply: {link}\n"
                f"The link expires on {invitation.expires_at:%d %b %Y %H:%M} UTC and can be used "
                "once. Do not share it.\n"
            ),
        )
    )
    invitation.status, invitation.sent_at = InvitationStatus.SENT.value, _now()
    invitation.delivery_mode, invitation.provider = receipt.mode, receipt.provider[:32]
    invitation.provider_message_id = receipt.message_id[:256]
    invitation.delivery_status = (
        DeliveryStatus.ACCEPTED_BY_PROVIDER.value
        if receipt.mode == "PROVIDER"
        else DeliveryStatus.CAPTURED_DEV.value
    )
    return clarifications_out(db, case.id)


# --- clarification (candidate) --------------------------------------------------------------------


def _candidate_case(db: Session, p: CandidatePrincipal, *, lock: bool = False) -> BgvCase:
    stmt = select(BgvCase).where(BgvCase.id == p.case_id)
    if lock:
        stmt = stmt.with_for_update()
    case = db.execute(stmt).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Case not found")
    return case


def _open_request(db: Session, case_id: uuid.UUID) -> ClarificationRequest | None:
    reqs = case_requests(db, case_id)
    if not reqs:
        return None
    latest = reqs[-1]
    return None if _responses(db, [latest.id]) else latest


def candidate_clarifications(
    db: Session, p: CandidatePrincipal, ip: str | None
) -> list[CandidateClarificationOut]:
    """What the candidate was asked (the analyst's message only - no internal review data)."""
    case = _candidate_case(db, p)
    reqs = case_requests(db, case.id)
    ids = [r.id for r in reqs]
    responses, attachments = _responses(db, ids), _attachments(db, ids)
    can = case.status == CaseStatus.CLARIFICATION_REQUIRED.value and active_consent(db, case.id)
    out = []
    for r in reqs:
        resp = responses.get(r.id)
        out.append(
            CandidateClarificationOut(
                id=r.id, message=r.message, created_at=r.created_at,
                status="RESPONDED" if resp else "OPEN",
                response_text=resp.response_text if resp else None,
                responded_at=resp.created_at if resp else None,
                attachments=attachments.get(r.id, []), can_respond=bool(can) and resp is None,
            )
        )  # fmt: skip
    if reqs:
        audit.record(
            db, candidate_event(p, AuditAction.CLARIFICATION_VIEWED, ip, {"requests": len(reqs)})
        )
    return out


def require_open_clarification(db: Session, case: BgvCase) -> ClarificationRequest:
    if case.status != CaseStatus.CLARIFICATION_REQUIRED.value:
        raise InvalidStateError("There is no open clarification request.")
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError("Give consent before responding.")
    req = _open_request(db, case.id)
    if req is None:
        raise InvalidStateError("There is no open clarification request.")
    return req


def attach_document(
    db: Session, p: CandidatePrincipal, request: ClarificationRequest, document_id: uuid.UUID,
    ip: str | None,
) -> None:  # fmt: skip
    db.add(
        ClarificationAttachment(
            organization_id=p.organization_id, case_id=p.case_id, request_id=request.id,
            document_id=document_id,
        )
    )  # fmt: skip
    db.flush()
    audit.record(
        db,
        candidate_event(p, AuditAction.CLARIFICATION_EVIDENCE_UPLOADED, ip,
                        {"request_id": str(request.id), "document_id": str(document_id)},
                        entity_type="clarification_request", entity_id=request.id),
    )  # fmt: skip


def upload_additional_evidence(
    db: Session, p: CandidatePrincipal, fields: DocumentFields, incoming: docs.IncomingFile,
    ip: str | None, settings: Settings, scanner: MalwareScanner, storage: DocumentStorage,
) -> list[CandidateClarificationOut]:  # fmt: skip
    """Stores a new document through the standard upload path (validation, malware scan,
    encrypted immutable version) and links it to the open clarification request."""
    from verifyai.modules.documents import service as docs

    case = _candidate_case(db, p, lock=True)
    req = require_open_clarification(db, case)
    doc = docs.upload_document(
        db, p, fields, incoming, ip, settings, scanner, storage,
        allowed_status=CaseStatus.CLARIFICATION_REQUIRED,
    )  # fmt: skip
    attach_document(db, p, req, doc.id, ip)
    return candidate_clarifications(db, p, ip)


def respond(
    db: Session, p: CandidatePrincipal, text: str | None, ip: str | None
) -> list[CandidateClarificationOut]:
    case = _candidate_case(db, p, lock=True)
    req = require_open_clarification(db, case)
    if not text:
        raise UnprocessableError("Enter your response.", extra={"field": "response_text"})
    db.add(
        ClarificationResponse(
            organization_id=case.organization_id, case_id=case.id, request_id=req.id,
            response_text=text, candidate_id=p.candidate_id,
        )
    )  # fmt: skip
    db.flush()
    attachments = len(_attachments(db, [req.id]).get(req.id, []))
    audit.record(
        db,
        candidate_event(p, AuditAction.CLARIFICATION_RESPONDED, ip,
                        {"request_id": str(req.id), "attachments": attachments},
                        entity_type="clarification_request", entity_id=req.id),
    )  # fmt: skip
    transition_as_candidate(db, p, case, CaseStatus.ANALYST_REVIEW, ip)
    return candidate_clarifications(db, p, ip)


# --- workspace (read model for the review page) ---------------------------------------------------


def _workspace_items(
    db: Session, actor: Principal, case: BgvCase, run: ComparisonRun, items: list[Discrepancy]
) -> list[DiscrepancyReviewOut]:
    ids = [d.id for d in items]
    history = resolutions_by_discrepancy(db, ids)
    notes = notes_by_discrepancy(db, ids)
    per_d, _ = latest_explanations(db, run.id)
    requests = _requests_by_discrepancy(case_requests(db, case.id))
    names = _names(
        db,
        {r.resolved_by for rs in history.values() for r in rs}
        | {n.created_by for ns in notes.values() for n in ns},
    )
    can_act = can_review(actor, case) and CaseStatus(case.status) in ACTIVE_REVIEW
    out = []
    for d in items:
        hist = history.get(d.id, [])
        current = hist[0] if hist else None
        escalated = is_escalated(notes.get(d.id, []), len(hist))
        exp = per_d.get(d.id)
        out.append(
            DiscrepancyReviewOut(
                discrepancy_id=d.id,
                state=review_state(
                    ResolutionType(current.resolution) if current else None, escalated=escalated
                ),
                resolution=_resolution_out(current, names) if current else None,
                history=[_resolution_out(r, names) for r in hist],
                explanation=explanation_out(exp) if exp else None,
                clarification_request_ids=[r.id for r in requests.get(d.id, [])],
                notes=[_note_out(n, names) for n in notes.get(d.id, [])],
                escalated=escalated,
                can_decide=can_act and (not escalated or _is_admin(actor)),
            )
        )  # fmt: skip
    return out


def review_counts(db: Session, run: ComparisonRun) -> tuple[PreliminaryOutcome, int, int, int]:
    """Outcome implied by human decisions, and the open / follow-up / escalated counts.

    An escalated discrepancy counts as open (it needs an administrator's decision) and keeps its
    comparison impact until then."""
    items = run_discrepancies(db, run.id)
    ids = [d.id for d in items]
    history = resolutions_by_discrepancy(db, ids)
    notes = notes_by_discrepancy(db, ids)
    reviewed: list[ReviewedItem] = []
    open_count = follow_up = escalated_count = 0
    for d in items:
        h = history.get(d.id, [])
        escalated = is_escalated(notes.get(d.id, []), len(h))
        res = ResolutionType(h[0].resolution) if h and not escalated else None
        state = review_state(res, escalated=escalated)
        open_count += state in (ReviewState.OPEN, ReviewState.ESCALATED)
        follow_up += state == ReviewState.FOLLOW_UP
        escalated_count += escalated
        reviewed.append(ReviewedItem(Impact(d.impact), res))
    return reviewed_outcome(reviewed), open_count, follow_up, escalated_count


def reviewed_outcome_for(db: Session, run: ComparisonRun) -> tuple[PreliminaryOutcome, int, int]:
    outcome, open_count, follow_up, _ = review_counts(db, run)
    return outcome, open_count, follow_up


def latest_report_brief(db: Session, case_id: uuid.UUID) -> ReportBrief | None:
    rep = db.execute(
        select(PreliminaryReport)
        .where(PreliminaryReport.case_id == case_id)
        .order_by(PreliminaryReport.version_no.desc())
        .limit(1)
    ).scalar_one_or_none()
    if rep is None:
        return None
    approved = db.execute(
        select(ReportApproval.id).where(ReportApproval.report_id == rep.id)
    ).first()
    return ReportBrief(
        id=rep.id, version_no=rep.version_no,
        status=ReportStatus.APPROVED if approved else ReportStatus.DRAFT,
        outcome=PreliminaryOutcome(rep.outcome), created_at=rep.created_at,
    )  # fmt: skip


def workspace(db: Session, actor: Principal, case: BgvCase, run: ComparisonRun) -> ReviewWorkspace:
    items = run_discrepancies(db, run.id)
    _, per_s = latest_explanations(db, run.id)
    outcome, open_count, follow_up, escalated = review_counts(db, run)
    return ReviewWorkspace(
        can_act=can_review(actor, case) and CaseStatus(case.status) in ACTIVE_REVIEW,
        discrepancies=_workspace_items(db, actor, case, run, items),
        section_explanations={k: explanation_out(v) for k, v in per_s.items()},
        clarifications=clarifications_out(db, case.id),
        open_count=open_count, follow_up_count=follow_up, escalated_count=escalated,
        reviewed_outcome=outcome,
        latest_report=latest_report_brief(db, case.id),
    )  # fmt: skip
