"""Read-only dashboard aggregates and analyst queues (tenant-scoped by RLS)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ColumnElement, Select, func, select, text
from sqlalchemy.orm import Session, aliased

from verifyai.modules.cases import domain
from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.cases.schemas import AnalystQueues, DashboardSummary, QueueItem
from verifyai.modules.identity.models import User

QUEUE_LIMIT = 25


def _status_in(statuses: frozenset[CaseStatus]) -> ColumnElement[bool]:
    return BgvCase.status.in_([s.value for s in statuses])


def _count(condition: ColumnElement[bool]) -> Any:
    return func.count().filter(condition)


def dashboard_summary(db: Session) -> DashboardSummary:
    open_case = ~_status_in(domain.CLOSED)
    row = db.execute(
        select(
            _count(BgvCase.status != CaseStatus.CANCELLED.value).label("total_cases"),
            _count(_status_in(domain.AWAITING_CONSENT)).label("awaiting_consent"),
            _count(_status_in(domain.AWAITING_DOCUMENTS)).label("awaiting_documents"),
            _count(_status_in(domain.AI_PROCESSING)).label("ai_processing"),
            _count(_status_in(domain.EXTRACTION_REVIEW)).label("extraction_review"),
            _count(_status_in(domain.CLARIFICATION_PENDING)).label("clarification_pending"),
            _count(
                open_case
                & (BgvCase.preliminary_outcome == PreliminaryOutcome.REVIEW_REQUIRED.value)
            ).label("review_required"),
            _count(_status_in(domain.READY_FOR_HUMAN_VERIFICATION)).label(
                "ready_for_human_verification"
            ),
            _count(_status_in(domain.COMPLETED)).label("completed_preliminary_reviews"),
            _count(
                open_case
                & (BgvCase.preliminary_outcome == PreliminaryOutcome.NO_MISMATCH_DETECTED.value)
            ).label("no_mismatch_detected"),
            _count(
                open_case & (BgvCase.preliminary_outcome == PreliminaryOutcome.INCOMPLETE.value)
            ).label("incomplete"),
        )
    ).one()
    docs = db.execute(
        text(_DOCUMENTS_REQUIRING_REVIEW), {"closed": [s.value for s in domain.CLOSED]}
    ).scalar_one()
    return DashboardSummary.model_validate({**row._asdict(), "documents_requiring_review": docs})


# Current (latest version, latest analysis) documents of open cases that a person still needs to
# look at: extracted values not yet reviewed, or a reading-quality problem.
_DOCUMENTS_REQUIRING_REVIEW = """
    WITH latest_version AS (
        SELECT DISTINCT ON (v.document_id) v.id, v.document_id
        FROM document_versions v ORDER BY v.document_id, v.version_no DESC
    ), latest_analysis AS (
        SELECT DISTINCT ON (a.version_id) a.id, a.version_id, a.quality
        FROM document_analyses a ORDER BY a.version_id, a.run_no DESC
    )
    SELECT count(*) FROM candidate_documents d
    JOIN bgv_cases c ON c.id = d.case_id
    JOIN latest_version lv ON lv.document_id = d.id
    JOIN latest_analysis la ON la.version_id = lv.id
    WHERE d.removed_at IS NULL AND NOT (c.status = ANY(:closed))
      AND (la.quality IN ('LOW_QUALITY', 'INCOMPLETE', 'UNREADABLE')
           OR EXISTS (SELECT 1 FROM extracted_fields f
                      WHERE f.analysis_id = la.id AND f.review_status = 'PENDING'
                        AND f.value IS NOT NULL))
"""


def _queue_query() -> Select[*tuple[Any, ...]]:
    analyst = aliased(User)
    return (
        select(
            BgvCase.id.label("case_id"),
            BgvCase.case_reference,
            Candidate.full_name.label("candidate_name"),
            BgvCase.status,
            BgvCase.preliminary_outcome,
            analyst.full_name.label("assigned_analyst_name"),
            BgvCase.status_changed_at,
        )
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .outerjoin(analyst, analyst.id == BgvCase.assigned_analyst_id)
        .order_by(BgvCase.status_changed_at, BgvCase.case_reference)  # oldest first
        .limit(QUEUE_LIMIT)
    )


def _items(db: Session, stmt: Select[*tuple[Any, ...]]) -> list[QueueItem]:
    return [QueueItem.model_validate(r._asdict()) for r in db.execute(stmt)]


def analyst_queues(db: Session, user_id: uuid.UUID) -> AnalystQueues:
    actionable = _status_in(domain.ANALYST_ACTIONABLE)
    return AnalystQueues(
        my_queue=_items(
            db, _queue_query().where(actionable, BgvCase.assigned_analyst_id == user_id)
        ),
        unassigned=_items(
            db, _queue_query().where(actionable, BgvCase.assigned_analyst_id.is_(None))
        ),
        awaiting_candidate=_items(db, _queue_query().where(_status_in(domain.AWAITING_CANDIDATE))),
    )
