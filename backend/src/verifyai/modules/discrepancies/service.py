"""Preliminary comparison: complete extraction review, run the deterministic rules, read results.

* Reading requires ``discrepancies:read``.
* Completing extraction review and re-running require ``reviews:manage`` and that the actor is an
  administrator or the case's assigned analyst (same rule as field review).
* Completing extraction review needs every extracted value to have a human decision, and active
  candidate consent. The case then moves to PRELIMINARY_REVIEW and the rules run.
* No AI is involved: ``rules.evaluate`` is deterministic. Each run is stored write-once with its
  ruleset version and an input digest; the latest run's outcome is the case's preliminary outcome.
* Audit details carry ids, codes and counts only - never compared values.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.errors import InvalidStateError, PermissionDeniedError, UnprocessableError
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.service import ConsentRequiredError, active_consent
from verifyai.modules.cases.domain import (
    CaseStatus,
    InvalidTransitionError,
    PreliminaryOutcome,
    check_transition,
)
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.discrepancies import review as rv
from verifyai.modules.discrepancies.enrichment import assess
from verifyai.modules.discrepancies.evidence import digest, load_case_evidence, pending_value_count
from verifyai.modules.discrepancies.models import ComparisonRun, Discrepancy
from verifyai.modules.discrepancies.rules import EngineResult, evaluate
from verifyai.modules.discrepancies.schemas import (
    ComparisonRunOut,
    DiscrepancyOut,
    EvidenceRefOut,
    MatrixSectionOut,
    PreliminaryReview,
)
from verifyai.modules.identity.models import User
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.service import _case, can_review


def _event(
    actor: Principal | None, action: AuditAction, case_id: uuid.UUID, ip: str | None,
    details: dict[str, Any] | None = None, *, org: uuid.UUID | None = None,
    actor_type: ActorType = ActorType.USER,
    outcome: AuditOutcome = AuditOutcome.SUCCESS, entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None,
) -> AuditEvent:  # fmt: skip
    return AuditEvent(
        action=action, outcome=outcome, actor_type=actor_type,
        organization_id=org or (actor.organization_id if actor else None),
        actor_id=actor.user_id if actor and actor_type == ActorType.USER else None,
        entity_type=entity_type, entity_id=str(entity_id or case_id), case_id=case_id,
        ip_address=ip, details=details,
    )  # fmt: skip


def _require_reviewer(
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
        "Only the case's assigned analyst or an administrator can run the preliminary comparison"
    )


def _latest_run(db: Session, case_id: uuid.UUID) -> ComparisonRun | None:
    return db.execute(
        select(ComparisonRun)
        .where(ComparisonRun.case_id == case_id)
        .order_by(ComparisonRun.run_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def _run_out(db: Session, run: ComparisonRun) -> ComparisonRunOut:
    rows = db.execute(
        select(Discrepancy).where(Discrepancy.run_id == run.id).order_by(Discrepancy.position)
    ).scalars()
    name = db.execute(select(User.full_name).where(User.id == run.triggered_by)).scalar()
    return ComparisonRunOut(
        id=run.id, run_no=run.run_no, ruleset_version=run.ruleset_version, trigger=run.trigger,
        outcome=PreliminaryOutcome(run.outcome), summary=run.summary,
        input_digest=run.input_digest, triggered_by_name=name, created_at=run.created_at,
        sections=[MatrixSectionOut.model_validate(s) for s in run.matrix],
        discrepancies=[
            DiscrepancyOut(
                id=d.id, code=d.code, impact=d.impact, subject_type=d.subject_type,
                subject_id=d.subject_id, field_name=d.field_name, rule_id=d.rule_id,
                title=d.title, explanation=d.explanation,
                evidence=[EvidenceRefOut.model_validate(e) for e in d.evidence],
                severity=d.severity, recommended_action=d.recommended_action, details=d.details,
            )
            for d in rows
        ],
    )  # fmt: skip


def _view(db: Session, actor: Principal, case: BgvCase) -> PreliminaryReview:
    run = _latest_run(db, case.id)
    reviewer = can_review(actor, case)
    status = CaseStatus(case.status)
    return PreliminaryReview(
        case_status=status,
        preliminary_outcome=PreliminaryOutcome(case.preliminary_outcome)
        if case.preliminary_outcome
        else None,
        can_complete_extraction_review=reviewer and status == CaseStatus.EXTRACTION_REVIEW,
        can_rerun=reviewer and status == CaseStatus.PRELIMINARY_REVIEW,
        pending_values=pending_value_count(db, case.id)
        if status == CaseStatus.EXTRACTION_REVIEW
        else 0,
        run=_run_out(db, run) if run else None,
        review=rv.workspace(db, actor, case, run) if run else None,
    )


def preliminary_review(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None
) -> PreliminaryReview:
    case = _case(db, case_id)
    view = _view(db, actor, case)
    audit.record(
        db,
        _event(actor, AuditAction.PRELIMINARY_REVIEW_VIEWED, case.id, ip,
               {"run_id": str(view.run.id) if view.run else None}),
    )  # fmt: skip
    return view


def _persist(
    db: Session, actor: Principal | None, case: BgvCase, result: EngineResult, input_digest: str,
    trigger: str,
) -> ComparisonRun:  # fmt: skip
    run_no = (
        db.execute(
            select(func.max(ComparisonRun.run_no)).where(ComparisonRun.case_id == case.id)
        ).scalar()
        or 0
    ) + 1
    run = ComparisonRun(
        organization_id=case.organization_id, case_id=case.id, run_no=run_no,
        ruleset_version=result.ruleset_version, trigger=trigger, outcome=result.outcome.value,
        summary=result.summary(), matrix=result.matrix(), input_digest=input_digest,
        triggered_by=actor.user_id if actor else None,
    )  # fmt: skip
    db.add(run)
    db.flush()
    regions = _field_regions(db, result.findings)
    for i, f in enumerate(result.findings):
        a = assess(f, regions)
        db.add(
            Discrepancy(
                organization_id=case.organization_id, case_id=case.id, run_id=run.id,
                position=i, code=f.code.value, impact=f.impact.value,
                subject_type=f.subject_type.value, subject_id=f.subject_id,
                field_name=f.field_name, rule_id=f.rule_id, title=f.title,
                explanation=f.explanation, evidence=[e.as_dict() for e in f.evidence],
                severity=a.severity, recommended_action=a.recommended_action, details=a.details,
            )
        )  # fmt: skip
    db.flush()
    return run


def _field_regions(db: Session, findings: Any) -> dict[str, Any]:
    """Bounding boxes of the extracted fields that findings cite (when the reading has one)."""
    import uuid as _uuid

    from verifyai.modules.intelligence.models import ExtractedField

    ids = set()
    for f in findings:
        for e in f.evidence:
            if e.field_id:
                try:
                    ids.add(_uuid.UUID(e.field_id))
                except ValueError:
                    continue
    if not ids:
        return {}
    rows = db.execute(
        select(ExtractedField.id, ExtractedField.bounding_box).where(ExtractedField.id.in_(ids))
    ).all()
    return {str(i): box for i, box in rows if box}


def _run(
    db: Session, actor: Principal | None, case: BgvCase, ip: str | None, trigger: str
) -> ComparisonRun:
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError(
            "The candidate's consent is not active, so their information cannot be compared."
        )
    evidence = load_case_evidence(db, case.id, date.today())
    result = evaluate(evidence)
    run = _persist(db, actor, case, result, digest(evidence), trigger)
    previous = case.preliminary_outcome
    case.preliminary_outcome = result.outcome.value
    summary = result.summary()
    audit.record(
        db,
        _event(actor, AuditAction.COMPARISON_COMPLETED, case.id, ip,
               {"run_id": str(run.id), "run_no": run.run_no, "trigger": trigger,
                "ruleset_version": result.ruleset_version, "outcome": result.outcome.value,
                "previous_outcome": previous, "findings": summary["findings"],
                "by_code": summary["by_code"], "input_digest": run.input_digest},
               org=case.organization_id, actor_type=ActorType.SYSTEM,
               entity_type="comparison_run", entity_id=run.id),
    )  # fmt: skip
    return run


def complete_extraction_review(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None
) -> PreliminaryReview:
    case = _case(db, case_id, lock=True)
    _require_reviewer(db, actor, case, ip, "complete_extraction_review")
    if case.status != CaseStatus.EXTRACTION_REVIEW.value:
        raise InvalidStateError("Extraction review can only be completed during extraction review.")
    pending = pending_value_count(db, case.id)
    if pending:
        raise UnprocessableError(
            f"{pending} extracted value(s) still need a review decision before the comparison "
            "can run."
        )
    source = CaseStatus(case.status)
    try:
        check_transition(source, CaseStatus.PRELIMINARY_REVIEW, ActorType.USER.value)
    except InvalidTransitionError as exc:  # pragma: no cover - guarded by the status check
        raise InvalidStateError(str(exc)) from exc
    case.status = CaseStatus.PRELIMINARY_REVIEW.value
    case.status_changed_at = datetime.now(UTC)
    audit.record(db, _event(actor, AuditAction.EXTRACTION_REVIEW_COMPLETED, case.id, ip))
    audit.record(
        db,
        _event(actor, AuditAction.CASE_STATUS_CHANGED, case.id, ip,
               {"from": source.value, "to": CaseStatus.PRELIMINARY_REVIEW.value}),
    )  # fmt: skip
    _run(db, actor, case, ip, "EXTRACTION_REVIEW_COMPLETED")
    db.flush()
    return _view(db, actor, case)


def rerun(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None) -> PreliminaryReview:
    case = _case(db, case_id, lock=True)
    _require_reviewer(db, actor, case, ip, "rerun_comparison")
    if case.status != CaseStatus.PRELIMINARY_REVIEW.value:
        raise InvalidStateError("The comparison can only be re-run during preliminary review.")
    _run(db, actor, case, ip, "RERUN")
    db.flush()
    return _view(db, actor, case)
