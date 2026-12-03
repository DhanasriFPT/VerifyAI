from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence import service as svc
from verifyai.modules.intelligence.pipeline import ProcessingDeps, process_case
from verifyai.modules.intelligence.schemas import (
    CaseIntelligence,
    DocumentAnalysisDetail,
    ExtractedFieldOut,
    ProcessingRequested,
    ReviewRequest,
)

router = APIRouter(prefix="/cases/{case_id}", tags=["document-intelligence"])

_read = require_permission(Permission.DOCUMENTS_READ)
_review = require_permission(Permission.REVIEWS_MANAGE)


def processing_deps(request: Request) -> ProcessingDeps:
    state = request.app.state
    from verifyai.modules.screening.service import screening_options

    return ProcessingDeps(
        state.sessionmaker,
        state.document_analyzer,
        state.document_storage,
        screening_options(state.settings),
        state.agent_registry if state.settings.auto_ai_analysis else None,
        state.settings.auto_draft_report,
    )


@router.get("/intelligence", response_model=CaseIntelligence)
def case_intelligence(
    case_id: uuid.UUID, actor: Principal = Depends(_read), db: Session = Depends(get_db)
) -> CaseIntelligence:
    return svc.case_intelligence(db, actor, case_id)


@router.get("/documents/{document_id}/analysis", response_model=DocumentAnalysisDetail)
def document_analysis(
    case_id: uuid.UUID, document_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_read), db: Session = Depends(get_db),
) -> DocumentAnalysisDetail:  # fmt: skip
    return svc.document_analysis(db, actor, case_id, document_id, client_ip(request))


@router.post("/fields/{field_id}/review", response_model=ExtractedFieldOut)
def review_field(
    case_id: uuid.UUID, field_id: uuid.UUID, body: ReviewRequest, request: Request,
    actor: Principal = Depends(_review), db: Session = Depends(get_db),
) -> ExtractedFieldOut:  # fmt: skip
    from verifyai.modules.discrepancies.automatic import refresh

    out = svc.review_field(db, actor, case_id, field_id, body, client_ip(request))
    state = request.app.state
    refresh(db, case_id, state.agent_registry if state.settings.auto_ai_analysis else None)
    return out


@router.post(
    "/processing/run", response_model=ProcessingRequested, status_code=status.HTTP_202_ACCEPTED
)
def run_processing(
    case_id: uuid.UUID, request: Request, background: BackgroundTasks,
    actor: Principal = Depends(_review), db: Session = Depends(get_db),
) -> ProcessingRequested:  # fmt: skip
    result = svc.request_processing(db, actor, case_id, client_ip(request))
    db.commit()  # the job runs in its own transaction; release this request's locks first
    background.add_task(process_case, processing_deps(request), actor.organization_id, case_id)
    return ProcessingRequested(status=result)
