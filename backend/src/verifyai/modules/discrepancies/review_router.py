"""Staff API for human review of discrepancies and the preliminary report."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.discrepancies import report as rep
from verifyai.modules.discrepancies import review as rv
from verifyai.modules.discrepancies.review_schemas import (
    ClarificationIn,
    ClarificationOut,
    DiscrepancyReviewOut,
    ExplanationsGenerated,
    ReportApprovalIn,
    ReportView,
    ResolutionIn,
    ReviewNoteIn,
)
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.service import _case

router = APIRouter(prefix="/cases/{case_id}", tags=["human-review"])

_read = require_permission(Permission.DISCREPANCIES_READ)
_act = require_permission(Permission.REVIEWS_MANAGE)
_reports = require_permission(Permission.REPORTS_READ)


@router.post("/preliminary-review/explanations", response_model=ExplanationsGenerated)
def generate_explanations(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> ExplanationsGenerated:  # fmt: skip
    """AI explains the latest run's discrepancies neutrally (it never resolves them)."""
    return rv.generate_explanations(
        db, actor, case_id, request.app.state.ai_gateway, client_ip(request)
    )


@router.post("/discrepancies/{discrepancy_id}/resolutions", response_model=DiscrepancyReviewOut)
def resolve(
    case_id: uuid.UUID, discrepancy_id: uuid.UUID, body: ResolutionIn, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> DiscrepancyReviewOut:  # fmt: skip
    """Record a human decision (a new version; earlier decisions are kept)."""
    return rv.resolve(db, actor, case_id, discrepancy_id, body, client_ip(request))


@router.post(
    "/discrepancies/{discrepancy_id}/notes", response_model=DiscrepancyReviewOut, status_code=201
)
def add_note(
    case_id: uuid.UUID, discrepancy_id: uuid.UUID, body: ReviewNoteIn, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> DiscrepancyReviewOut:  # fmt: skip
    """Add an internal comment, or escalate the finding to an administrator."""
    return rv.add_note(db, actor, case_id, discrepancy_id, body, client_ip(request))


@router.get("/clarifications", response_model=list[ClarificationOut])
def list_clarifications(
    case_id: uuid.UUID, actor: Principal = Depends(_read), db: Session = Depends(get_db)
) -> list[ClarificationOut]:
    _case(db, case_id)  # 404 for other tenants' cases
    return rv.clarifications_out(db, case_id)


@router.post("/clarifications", response_model=list[ClarificationOut], status_code=201)
def request_clarification(
    case_id: uuid.UUID, body: ClarificationIn, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> list[ClarificationOut]:  # fmt: skip
    """Ask the candidate to clarify selected discrepancies; sends a new single-use link."""
    state = request.app.state
    return rv.request_clarification(
        db, actor, case_id, body, client_ip(request), state.settings, state.notifier
    )


@router.get("/report", response_model=ReportView)
def get_report(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_reports), db: Session = Depends(get_db),
) -> ReportView:  # fmt: skip
    """Latest report version for reviewers; approved reports only for other report readers."""
    return rep.view(db, actor, case_id, client_ip(request))


@router.post("/report", response_model=ReportView, status_code=201)
def generate_report(
    case_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> ReportView:  # fmt: skip
    return rep.generate(db, actor, case_id, client_ip(request))


@router.post("/report/{report_id}/approve", response_model=ReportView)
def approve_report(
    case_id: uuid.UUID, report_id: uuid.UUID, body: ReportApprovalIn, request: Request,
    actor: Principal = Depends(_act), db: Session = Depends(get_db),
) -> ReportView:  # fmt: skip
    return rep.approve(db, actor, case_id, report_id, body, client_ip(request))
