"""Staff work lists across all cases of the organisation (read-only)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.identity.deps import require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.worklists import service
from verifyai.modules.worklists.service import DiscrepanciesOverview, DocumentsOverview

router = APIRouter(tags=["work-lists"])


@router.get("/documents", response_model=DocumentsOverview)
def list_documents(
    q: str | None = Query(default=None, max_length=100),
    document_type: str | None = Query(default=None, max_length=48),
    view: Literal["all", "attention", "reading", "not_screened"] = "all",
    actor: Principal = Depends(require_permission(Permission.DOCUMENTS_READ)),
    db: Session = Depends(get_db),
) -> DocumentsOverview:
    """Current version of every candidate document, with reading and screening state."""
    return service.documents_overview(db, q=q, document_type=document_type, view=view)


@router.get("/discrepancies", response_model=DiscrepanciesOverview)
def list_discrepancies(
    q: str | None = Query(default=None, max_length=100),
    state: Literal["OPEN", "FOLLOW_UP", "RESOLVED"] | None = None,
    severity: Literal["HIGH", "MEDIUM", "LOW", "INFORMATIONAL", "NOT_ASSESSED"] | None = None,
    actor: Principal = Depends(require_permission(Permission.DISCREPANCIES_READ)),
    db: Session = Depends(get_db),
) -> DiscrepanciesOverview:
    """Findings of each case's latest comparison run, with their review state."""
    return service.discrepancies_overview(db, q=q, state=state, severity=severity)
