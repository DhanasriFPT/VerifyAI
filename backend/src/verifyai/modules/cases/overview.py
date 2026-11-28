"""Dashboard overview panels (tenant-scoped by RLS; each panel gated by the permission its data
needs). Counts and identifiers only - no document text, field values or candidate contact data.

* recent_cases ............ cases:read
* document_quality ........ documents:read  (latest analysis of each current document)
* open_discrepancies ...... discrepancies:read  (latest comparison run, no human decision yet)
* processing_status ....... documents:read
* attention_cases ......... cases:read  (open cases a person should act on, oldest first)
* reviewer_activity ....... cases:read  (recent human review actions; same data as case activity)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, CaseStatus, EvidenceType
from verifyai.modules.cases.schemas import (
    AttentionCase,
    DashboardOverview,
    DocumentQualityPanel,
    OpenDiscrepanciesPanel,
    ProcessingPanel,
    QualityIssue,
    RecentCase,
    ReviewerActivity,
)
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

RECENT_LIMIT = 8
ISSUE_LIMIT = 10
OPEN_STATUSES = tuple(
    s.value
    for s in CaseStatus
    if s
    not in (
        CaseStatus.CANCELLED,
        CaseStatus.PRELIMINARY_REVIEW_COMPLETED,
        CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION,
    )
)

# Latest analysis of the latest version of every active document of an open case.
_CURRENT_ANALYSES = """
    WITH latest_version AS (
        SELECT DISTINCT ON (v.document_id) v.id, v.document_id
        FROM document_versions v
        ORDER BY v.document_id, v.version_no DESC
    ), latest_analysis AS (
        SELECT DISTINCT ON (a.version_id) a.version_id, a.quality, a.status
        FROM document_analyses a
        ORDER BY a.version_id, a.run_no DESC
    )
    SELECT c.id AS case_id, c.case_reference, d.id AS document_id, d.document_type,
           la.quality, la.status
    FROM candidate_documents d
    JOIN bgv_cases c ON c.id = d.case_id
    JOIN latest_version lv ON lv.document_id = d.id
    LEFT JOIN latest_analysis la ON la.version_id = lv.id
    WHERE d.removed_at IS NULL AND c.status = ANY(:open)
"""

_OPEN_DISCREPANCIES = """
    WITH latest_run AS (
        SELECT DISTINCT ON (r.case_id) r.id, r.case_id
        FROM comparison_runs r
        ORDER BY r.case_id, r.run_no DESC
    )
    SELECT d.code, d.case_id
    FROM discrepancies d
    JOIN latest_run lr ON lr.id = d.run_id
    JOIN bgv_cases c ON c.id = d.case_id
    WHERE c.status = ANY(:open)
      AND NOT EXISTS (SELECT 1 FROM discrepancy_resolutions x WHERE x.discrepancy_id = d.id)
"""


def _recent(db: Session) -> list[RecentCase]:
    rows = db.execute(
        text(
            """
            SELECT c.id AS case_id, c.case_reference, k.full_name AS candidate_name, c.status,
                   c.preliminary_outcome, u.full_name AS assigned_analyst_name,
                   c.status_changed_at
            FROM bgv_cases c
            JOIN candidates k ON k.id = c.candidate_id
            LEFT JOIN users u ON u.id = c.assigned_analyst_id
            WHERE c.status <> 'CANCELLED'
            ORDER BY c.status_changed_at DESC, c.case_reference
            LIMIT :n
            """
        ),
        {"n": RECENT_LIMIT},
    )
    return [RecentCase.model_validate(r._asdict()) for r in rows]


def _quality(rows: list[Any]) -> DocumentQualityPanel:
    counts = {"READABLE": 0, "LOW_QUALITY": 0, "INCOMPLETE": 0, "UNREADABLE": 0, "NOT_ANALYSED": 0}
    issues: list[QualityIssue] = []
    for r in rows:
        key = "NOT_ANALYSED" if r.quality is None else r.quality
        if r.status == "FAILED":
            key = "UNREADABLE"
        counts[key] = counts.get(key, 0) + 1
        if key in ("LOW_QUALITY", "INCOMPLETE", "UNREADABLE") and len(issues) < ISSUE_LIMIT:
            et = EvidenceType(r.document_type)
            issues.append(
                QualityIssue(
                    case_id=r.case_id, case_reference=r.case_reference,
                    document_id=r.document_id, document_label=EVIDENCE_CATALOGUE[et][1],
                    quality=key,
                )
            )  # fmt: skip
    return DocumentQualityPanel(counts=counts, issues=issues)


def _processing(db: Session, rows: list[Any]) -> ProcessingPanel:
    since = datetime.now(UTC) - timedelta(days=7)
    stats = db.execute(
        text(
            """
            SELECT
              count(*) FILTER (WHERE status = 'COMPLETED') AS completed,
              count(*) FILTER (WHERE status = 'COMPLETED_WITH_ERRORS') AS completed_with_errors,
              count(*) FILTER (WHERE status = 'FAILED') AS failed
            FROM document_analyses WHERE created_at >= :since
            """
        ),
        {"since": since},
    ).one()
    queued = db.execute(
        text(
            "SELECT count(*) AS n, min(status_changed_at) AS oldest FROM bgv_cases "
            "WHERE status = 'AI_PROCESSING'"
        )
    ).one()
    oldest = (
        int((datetime.now(UTC) - queued.oldest).total_seconds() // 60) if queued.oldest else None
    )
    return ProcessingPanel(
        cases_queued=queued.n, oldest_queued_minutes=oldest,
        analyses_last_7_days_completed=stats.completed,
        analyses_last_7_days_with_errors=stats.completed_with_errors,
        analyses_last_7_days_failed=stats.failed,
        documents_awaiting_analysis=sum(1 for r in rows if r.quality is None),
    )  # fmt: skip


def _open_discrepancies(db: Session) -> OpenDiscrepanciesPanel:
    rows = list(db.execute(text(_OPEN_DISCREPANCIES), {"open": list(OPEN_STATUSES)}))
    by_code: dict[str, int] = {}
    for r in rows:
        by_code[r.code] = by_code.get(r.code, 0) + 1
    return OpenDiscrepanciesPanel(
        total=len(rows), cases=len({r.case_id for r in rows}),
        by_code=dict(sorted(by_code.items(), key=lambda kv: (-kv[1], kv[0]))),
    )  # fmt: skip


ATTENTION_LIMIT = 8
ACTIVITY_LIMIT = 40  # grouped into a few lines by the UI
REVIEWER_ACTIONS = (
    "field.reviewed", "extraction_review.completed", "discrepancy.resolved",
    "clarification.requested", "report.generated", "report.approved",
)  # fmt: skip


def _attention(db: Session) -> list[AttentionCase]:
    rows = db.execute(
        text(
            """
            SELECT * FROM (
                SELECT c.id AS case_id, c.case_reference, k.full_name AS candidate_name, c.status,
                       c.preliminary_outcome, u.full_name AS assigned_analyst_name,
                       c.status_changed_at, c.due_date,
                       CASE
                         WHEN c.status = 'CLARIFICATION_REQUIRED' THEN 'CLARIFICATION_PENDING'
                         WHEN c.preliminary_outcome = 'INCOMPLETE' THEN 'INCOMPLETE'
                         WHEN c.preliminary_outcome = 'REVIEW_REQUIRED' THEN 'REVIEW_REQUIRED'
                         WHEN c.status = 'EXTRACTION_REVIEW' THEN 'EXTRACTION_REVIEW'
                         WHEN c.due_date < current_date THEN 'OVERDUE'
                       END AS reason
                FROM bgv_cases c
                JOIN candidates k ON k.id = c.candidate_id
                LEFT JOIN users u ON u.id = c.assigned_analyst_id
                WHERE c.status = ANY(:open)
            ) t
            WHERE reason IS NOT NULL
            ORDER BY status_changed_at, case_reference
            LIMIT :n
            """
        ),
        {"open": list(OPEN_STATUSES), "n": ATTENTION_LIMIT},
    )
    return [AttentionCase.model_validate(r._asdict()) for r in rows]


def _reviewer_activity(db: Session) -> list[ReviewerActivity]:
    rows = db.execute(
        text(
            """
            SELECT l.occurred_at, l.action, u.full_name AS actor_name, c.id AS case_id,
                   c.case_reference
            FROM audit_logs l
            JOIN bgv_cases c ON c.id = l.case_id
            LEFT JOIN users u ON u.id = l.actor_id
            WHERE l.action = ANY(:actions) AND l.actor_type = 'USER' AND l.outcome = 'SUCCESS'
            ORDER BY l.occurred_at DESC
            LIMIT :n
            """
        ),
        {"actions": list(REVIEWER_ACTIONS), "n": ACTIVITY_LIMIT},
    )
    return [ReviewerActivity.model_validate(r._asdict()) for r in rows]


def dashboard_overview(db: Session, actor: Principal) -> DashboardOverview:
    perms = actor.permissions
    docs_ok = Permission.DOCUMENTS_READ in perms
    analyses = (
        list(db.execute(text(_CURRENT_ANALYSES), {"open": list(OPEN_STATUSES)})) if docs_ok else []
    )
    return DashboardOverview(
        recent_cases=_recent(db) if Permission.CASES_READ in perms else None,
        document_quality=_quality(analyses) if docs_ok else None,
        open_discrepancies=(
            _open_discrepancies(db) if Permission.DISCREPANCIES_READ in perms else None
        ),
        processing_status=_processing(db, analyses) if docs_ok else None,
        attention_cases=_attention(db) if Permission.CASES_READ in perms else None,
        reviewer_activity=_reviewer_activity(db) if Permission.CASES_READ in perms else None,
    )
