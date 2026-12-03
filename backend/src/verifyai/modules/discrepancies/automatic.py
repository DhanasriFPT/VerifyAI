"""From the read documents to a draft report without a click.

As the system: accept the clearly read values, leave out the unclear ones, run the comparison rules,
run the AI agents and write a draft report. People decide the findings and approve the report; no
decision is made here, and nothing is recorded as if a person had done it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.modules.agents.orchestrator import Registry
from verifyai.modules.agents.service import run_automatic
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.service import active_consent
from verifyai.modules.cases.domain import CaseStatus, check_transition
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.discrepancies import report
from verifyai.modules.discrepancies.evidence import _current_analyses, _fields
from verifyai.modules.discrepancies.models import ComparisonRun
from verifyai.modules.discrepancies.review import latest_run
from verifyai.modules.discrepancies.rules import LOW_CONFIDENCE_THRESHOLD
from verifyai.modules.discrepancies.service import _run
from verifyai.modules.intelligence.domain import DocumentQuality, ReviewStatus
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField
from verifyai.modules.intelligence.service import _case

logger = logging.getLogger("verifyai.automatic")

TRIGGER = "AUTOMATIC"
UNCLEAR_FLAG = "low_source_text_confidence"


def _event(case: BgvCase, action: AuditAction, details: dict[str, object]) -> AuditEvent:
    return AuditEvent(
        action=action, outcome=AuditOutcome.SUCCESS, actor_type=ActorType.SYSTEM,
        organization_id=case.organization_id,
        entity_type="bgv_case", entity_id=str(case.id), case_id=case.id, details=details,
    )  # fmt: skip


def clearly_read(analysis: DocumentAnalysis, f: ExtractedField) -> bool:
    return (
        f.confidence >= LOW_CONFIDENCE_THRESHOLD
        and UNCLEAR_FLAG not in f.flags
        and analysis.quality != DocumentQuality.UNREADABLE.value
    )


def was_automatic(db: Session, case_id: uuid.UUID) -> bool:
    return (
        db.execute(
            select(ComparisonRun.id)
            .where(ComparisonRun.case_id == case_id, ComparisonRun.trigger == TRIGGER)
            .limit(1)
        ).first()
        is not None
    )


def _accept_and_compare(db: Session, case_id: uuid.UUID) -> bool:
    case = _case(db, case_id, lock=True)
    if case.status != CaseStatus.EXTRACTION_REVIEW.value or active_consent(db, case.id) is None:
        return False
    now = datetime.now(UTC)
    accepted: list[str] = []
    unclear: list[str] = []
    for _doc, _version, analysis in _current_analyses(db, case.id):
        if analysis is None:
            continue
        for f in _fields(db, analysis):
            # A decision a person already made stays as it is.
            if f.review_status != ReviewStatus.PENDING.value or f.value is None:
                continue
            clear = clearly_read(analysis, f)
            f.review_status = (
                ReviewStatus.AUTO_ACCEPTED if clear else ReviewStatus.AUTO_EXCLUDED
            ).value
            f.reviewed_value = f.value if clear else None
            f.reviewed_normalized_value = f.normalized_value if clear else None
            f.reviewed_at = now
            (accepted if clear else unclear).append(str(f.id))
    db.flush()
    audit.record(
        db,
        _event(case, AuditAction.FIELDS_AUTO_ACCEPTED,
               {"accepted": len(accepted), "not_clear": len(unclear),
                "accepted_fields": accepted, "not_clear_fields": unclear}),
    )  # fmt: skip
    source, target = CaseStatus.EXTRACTION_REVIEW, CaseStatus.PRELIMINARY_REVIEW
    check_transition(source, target, ActorType.SYSTEM.value)
    case.status = target.value
    case.status_changed_at = now
    audit.record(
        db,
        _event(case, AuditAction.CASE_STATUS_CHANGED,
               {"from": source.value, "to": target.value,
                "reason": "values_accepted_automatically"}),
    )  # fmt: skip
    _run(db, None, case, None, TRIGGER)
    db.flush()
    return True


def _draft(db: Session, case_id: uuid.UUID) -> None:
    try:
        with db.begin_nested():
            case = _case(db, case_id, lock=True)
            run = latest_run(db, case_id)
            if run is None or case.status != CaseStatus.PRELIMINARY_REVIEW.value:
                return
            report.draft(db, case, run)
    except Exception as exc:
        # Class name only: an exception message may quote candidate data.
        logger.error("automatic_report_failed", extra={"error": type(exc).__name__})


def after_comparison(db: Session, case_id: uuid.UUID, registry: Registry | None) -> None:
    """The agents and, for an automatically processed case, a new draft report."""
    if registry:
        run_automatic(db, case_id, registry)
    if was_automatic(db, case_id):
        _draft(db, case_id)


def process(db: Session, case_id: uuid.UUID, registry: Registry) -> bool:
    """Everything up to the draft report. If it cannot be done, the case simply stays in
    extraction review and the agents show early results."""
    try:
        with db.begin_nested():
            done = _accept_and_compare(db, case_id)
    except Exception as exc:
        logger.error("automatic_review_failed", extra={"error": type(exc).__name__})
        done = False
    after_comparison(db, case_id, registry)
    return done


def refresh(db: Session, case_id: uuid.UUID, registry: Registry | None) -> None:
    """After a person corrected a value of an automatically processed case: compare again."""
    case = _case(db, case_id, lock=True)
    if case.status != CaseStatus.PRELIMINARY_REVIEW.value or not was_automatic(db, case_id):
        return
    _run(db, None, case, None, TRIGGER)
    db.flush()
    after_comparison(db, case_id, registry)
