"""Read-only reports list (tenant-scoped by RLS).

One row per case: the latest report version the caller may read. People with
``discrepancies:read`` (analysts, auditors, administrators) see the latest version, draft or
approved; other report readers (HR) see approved versions only - the same rule as the individual
report view (``discrepancies.report.view``). Outcomes come from the stored report; nothing here is
decided or re-derived.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import Integer, func, select
from sqlalchemy.orm import Session

from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.discrepancies.review_domain import ReportStatus
from verifyai.modules.discrepancies.review_models import PreliminaryReport, ReportApproval
from verifyai.modules.discrepancies.rules import TITLES, DiscrepancyCode
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.reports.schemas import (
    FindingTypeCount,
    ReportListItem,
    ReportsOverview,
    ReportsSummary,
)

SYNTHETIC_EMAIL_DOMAIN = "@synthetic-candidate.example.com"
LIST_LIMIT = 200


def _visible_reports(actor: Principal) -> Any:
    """Latest visible report version per case, as a subquery."""
    stmt = select(
        PreliminaryReport.id,
        func.row_number()
        .over(partition_by=PreliminaryReport.case_id, order_by=PreliminaryReport.version_no.desc())
        .label("rn"),
    )
    if Permission.DISCREPANCIES_READ not in actor.permissions:
        stmt = stmt.join(ReportApproval, ReportApproval.report_id == PreliminaryReport.id)
    return stmt.subquery()


def overview(
    db: Session, actor: Principal, *, outcome: PreliminaryOutcome | None = None,
    report_status: ReportStatus | None = None, q: str | None = None,
) -> ReportsOverview:  # fmt: skip
    latest = _visible_reports(actor)
    counts = PreliminaryReport.content["counts"]
    stmt = (
        select(
            PreliminaryReport.id.label("report_id"),
            BgvCase.id.label("case_id"),
            BgvCase.case_reference,
            Candidate.full_name.label("candidate_name"),
            Candidate.candidate_code,
            Candidate.email,
            BgvCase.status.label("case_status"),
            PreliminaryReport.outcome,
            PreliminaryReport.version_no,
            counts["discrepancies"].astext.cast(Integer).label("findings"),
            counts["open"].astext.cast(Integer).label("open_findings"),
            BgvCase.created_at.label("case_created_at"),
            BgvCase.status_changed_at,
            PreliminaryReport.created_at.label("report_generated_at"),
            ReportApproval.created_at.label("approved_at"),
        )
        .join(latest, (latest.c.id == PreliminaryReport.id) & (latest.c.rn == 1))
        .join(BgvCase, BgvCase.id == PreliminaryReport.case_id)
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .outerjoin(ReportApproval, ReportApproval.report_id == PreliminaryReport.id)
        .where(BgvCase.status != CaseStatus.CANCELLED.value)
    )
    rows = [_item(r._asdict()) for r in db.execute(stmt)]
    summary = _summary(db, rows)

    items = rows
    if outcome is not None:
        items = [i for i in items if i.outcome == outcome]
    if report_status is not None:
        items = [i for i in items if i.report_status == report_status]
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            i for i in items
            if needle in i.case_reference.lower() or needle in i.candidate_name.lower()
            or needle in i.candidate_code.lower()
        ]  # fmt: skip
    items.sort(key=lambda i: (i.last_updated_at, i.case_reference), reverse=True)
    return ReportsOverview(summary=summary, items=items[:LIST_LIMIT])


def _item(r: dict[str, Any]) -> ReportListItem:
    stamps: list[datetime] = [
        t for t in (r["status_changed_at"], r["report_generated_at"], r["approved_at"]) if t
    ]
    return ReportListItem(
        report_id=r["report_id"], case_id=r["case_id"], case_reference=r["case_reference"],
        candidate_name=r["candidate_name"], candidate_code=r["candidate_code"],
        case_status=CaseStatus(r["case_status"]), outcome=PreliminaryOutcome(r["outcome"]),
        report_status=ReportStatus.APPROVED if r["approved_at"] else ReportStatus.DRAFT,
        version_no=r["version_no"], findings=r["findings"] or 0,
        open_findings=r["open_findings"] or 0, case_created_at=r["case_created_at"],
        report_generated_at=r["report_generated_at"], approved_at=r["approved_at"],
        last_updated_at=max(stamps),
        is_synthetic=(r["email"] or "").lower().endswith(SYNTHETIC_EMAIL_DOMAIN),
    )  # fmt: skip


def _findings_by_type(db: Session, rows: list[ReportListItem]) -> list[FindingTypeCount]:
    """Counts the findings listed in the given report versions (open and resolved)."""
    ids = [r.report_id for r in rows]
    counter: Counter[str] = Counter()
    if ids:
        content = PreliminaryReport.content
        for open_items, resolved in db.execute(
            select(content["open_discrepancies"], content["resolved_discrepancies"]).where(
                PreliminaryReport.id.in_(ids)
            )
        ):
            for item in [*(open_items or []), *(resolved or [])]:
                counter[str(item.get("code"))] += 1

    def title(code: str) -> str:
        try:
            return TITLES[DiscrepancyCode(code)]
        except ValueError:
            return code.replace("_", " ").capitalize()

    return [
        FindingTypeCount(code=code, title=title(code), count=n)
        for code, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _summary(db: Session, rows: list[ReportListItem]) -> ReportsSummary:
    total, processing = db.execute(
        select(
            func.count().filter(BgvCase.status != CaseStatus.CANCELLED.value),
            func.count().filter(BgvCase.status == CaseStatus.AI_PROCESSING.value),
        )
    ).one()

    def outcome(o: PreliminaryOutcome) -> int:
        return sum(1 for r in rows if r.outcome == o)

    approved = sum(1 for r in rows if r.report_status == ReportStatus.APPROVED)
    return ReportsSummary(
        total_cases=total, processing=processing, reports=len(rows),
        no_mismatch_detected=outcome(PreliminaryOutcome.NO_MISMATCH_DETECTED),
        review_required=outcome(PreliminaryOutcome.REVIEW_REQUIRED),
        incomplete=outcome(PreliminaryOutcome.INCOMPLETE),
        approved=approved, awaiting_approval=len(rows) - approved,
        findings_by_type=_findings_by_type(db, rows),
    )  # fmt: skip
