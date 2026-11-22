from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.discrepancies.review_domain import ReportStatus
from verifyai.modules.identity.deps import require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.reports import service
from verifyai.modules.reports.schemas import ReportsOverview

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("", response_model=ReportsOverview)
def list_reports(
    outcome: PreliminaryOutcome | None = None,
    status: ReportStatus | None = Query(default=None, description="DRAFT or APPROVED"),
    q: str | None = Query(default=None, max_length=100),
    actor: Principal = Depends(require_permission(Permission.REPORTS_READ)),
    db: Session = Depends(get_db),
) -> ReportsOverview:
    """Latest preliminary report per case with summary counts. Analysts, auditors and
    administrators see drafts too; other report readers see approved reports only."""
    return service.overview(db, actor, outcome=outcome, report_status=status, q=q)
