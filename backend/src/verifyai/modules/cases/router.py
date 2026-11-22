from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.cases import overview, service
from verifyai.modules.cases.schemas import AnalystQueues, DashboardOverview, DashboardSummary
from verifyai.modules.identity.deps import require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
def dashboard_summary(
    _: Principal = Depends(require_permission(Permission.DASHBOARD_VIEW)),
    db: Session = Depends(get_db),
) -> DashboardSummary:
    return service.dashboard_summary(db)


@router.get("/queues", response_model=AnalystQueues)
def analyst_queues(
    principal: Principal = Depends(require_permission(Permission.QUEUES_VIEW)),
    db: Session = Depends(get_db),
) -> AnalystQueues:
    return service.analyst_queues(db, principal.user_id)


@router.get("/overview", response_model=DashboardOverview)
def dashboard_overview(
    principal: Principal = Depends(require_permission(Permission.DASHBOARD_VIEW)),
    db: Session = Depends(get_db),
) -> DashboardOverview:
    """Recent cases, document quality issues, open discrepancies and processing status. Each
    panel is null unless the caller holds the permission its data needs."""
    return overview.dashboard_overview(db, principal)
