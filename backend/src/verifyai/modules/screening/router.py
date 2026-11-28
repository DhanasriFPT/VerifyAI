"""Staff API for document screening (read results, history, re-run)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import NotFoundError
from verifyai.db.session import get_db
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.documents.models import CandidateDocument
from verifyai.modules.identity.deps import client_ip, get_settings_dep, require_permission
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.service import _case
from verifyai.modules.screening.domain import RESULT_MEANING, RunTrigger, ScreeningResult
from verifyai.modules.screening.models import (
    DocumentScreeningArtifact,
    DocumentScreeningFinding,
    DocumentScreeningRun,
)
from verifyai.modules.screening.service import _label, read_and_screen, screening_options
from verifyai.modules.screening.statements import SCREENING_DISCLAIMER

router = APIRouter(prefix="/cases/{case_id}", tags=["document-screening"])

_read = require_permission(Permission.DOCUMENTS_READ)
_act = require_permission(Permission.REVIEWS_MANAGE)

DISCLAIMER = SCREENING_DISCLAIMER


class FindingOut(BaseModel):
    id: uuid.UUID
    provider: str
    code: str
    severity: str = Field(
        description="INFORMATIONAL, LOW, MEDIUM or HIGH - how much attention it needs, not a "
        "probability or score."
    )
    title: str
    explanation: str
    recommended_action: str
    method: str
    limitations: str
    evidence: dict[str, Any]
    page: int | None
    region: dict[str, float] | None
    tool: str
    tool_version: str


class ArtifactOut(BaseModel):
    id: uuid.UUID
    provider: str
    name: str
    kind: str = Field(description="REGION_OVERLAY or ELA_HEATMAP")
    page: int
    url: str = Field(description="Authorised, same-origin download (never a public link).")


class RunOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    run_no: int
    trigger: str
    status: str
    overall_result: ScreeningResult
    meaning: str
    config_version: str
    started_at: datetime
    completed_at: datetime
    requested_by_name: str | None
    checks: list[dict[str, Any]]
    findings: list[FindingOut]
    artifacts: list[ArtifactOut] = []


class DocumentScreeningOut(BaseModel):
    document_id: uuid.UUID
    label: str
    run_count: int
    latest: RunOut | None


class CaseScreeningOut(BaseModel):
    disclaimer: str
    documents: list[DocumentScreeningOut]


def _runs_out(db: Session, runs: list[DocumentScreeningRun]) -> list[RunOut]:
    if not runs:
        return []
    ids = [r.id for r in runs]
    findings: dict[uuid.UUID, list[FindingOut]] = {i: [] for i in ids}
    for f in db.execute(
        select(DocumentScreeningFinding)
        .where(DocumentScreeningFinding.run_id.in_(ids))
        .order_by(DocumentScreeningFinding.position)
    ).scalars():
        findings[f.run_id].append(FindingOut.model_validate(f, from_attributes=True))
    arts: dict[uuid.UUID, list[ArtifactOut]] = {i: [] for i in ids}
    for a in db.execute(
        select(DocumentScreeningArtifact)
        .where(DocumentScreeningArtifact.run_id.in_(ids))
        .order_by(
            DocumentScreeningArtifact.page, DocumentScreeningArtifact.kind.desc()
        )  # overlay before heatmap
    ).scalars():
        arts[a.run_id].append(
            ArtifactOut(
                id=a.id,
                provider=a.provider,
                name=a.name,
                kind=a.kind,
                page=a.page,
                url=f"/api/v1/cases/{a.case_id}/screening/artifacts/{a.id}",
            )
        )
    user_ids = {r.requested_by for r in runs if r.requested_by}
    names = (
        dict(
            db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).tuples().all()
        )
        if user_ids
        else {}
    )
    return [
        RunOut(
            id=r.id,
            document_id=r.document_id,
            version_id=r.version_id,
            run_no=r.run_no,
            trigger=r.trigger,
            status=r.status,
            overall_result=ScreeningResult(r.overall_result),
            meaning=RESULT_MEANING[ScreeningResult(r.overall_result)],
            config_version=r.config_version,
            started_at=r.started_at,
            completed_at=r.completed_at,
            requested_by_name=names.get(r.requested_by) if r.requested_by else None,
            checks=r.checks,
            findings=findings[r.id],
            artifacts=arts[r.id],
        )
        for r in runs
    ]


def _document(db: Session, case_id: uuid.UUID, document_id: uuid.UUID) -> CandidateDocument:
    doc = db.get(CandidateDocument, document_id)
    if doc is None or doc.case_id != case_id:
        raise NotFoundError("Document not found")
    return doc


@router.get("/screening", response_model=CaseScreeningOut)
def case_screening(
    case_id: uuid.UUID, _: Principal = Depends(_read), db: Session = Depends(get_db)
) -> CaseScreeningOut:
    """Latest screening run of every current document of the case."""
    _case(db, case_id)
    docs = list(
        db.execute(
            select(CandidateDocument)
            .where(CandidateDocument.case_id == case_id, CandidateDocument.removed_at.is_(None))
            .order_by(CandidateDocument.created_at)
        ).scalars()
    )
    out: list[DocumentScreeningOut] = []
    for d in docs:
        runs = list(
            db.execute(
                select(DocumentScreeningRun)
                .where(DocumentScreeningRun.document_id == d.id)
                .order_by(
                    DocumentScreeningRun.created_at.desc(), DocumentScreeningRun.run_no.desc()
                )
            ).scalars()
        )
        latest = _runs_out(db, runs[:1])
        out.append(
            DocumentScreeningOut(
                document_id=d.id,
                label=_label(d.document_type),
                run_count=len(runs),
                latest=latest[0] if latest else None,
            )
        )
    return CaseScreeningOut(disclaimer=DISCLAIMER, documents=out)


@router.get("/documents/{document_id}/screening/runs", response_model=list[RunOut])
def screening_history(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    _: Principal = Depends(_read),
    db: Session = Depends(get_db),
) -> list[RunOut]:
    """Every screening run of the document, newest first. Earlier runs are never changed."""
    _case(db, case_id)
    doc = _document(db, case_id, document_id)
    runs = list(
        db.execute(
            select(DocumentScreeningRun)
            .where(DocumentScreeningRun.document_id == doc.id)
            .order_by(DocumentScreeningRun.created_at.desc(), DocumentScreeningRun.run_no.desc())
        ).scalars()
    )
    return _runs_out(db, runs)


@router.post("/documents/{document_id}/screening/rerun", response_model=RunOut, status_code=201)
def rerun_screening(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(_act),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> RunOut:
    """Run the screening again; creates a new run and keeps the earlier ones."""
    case = _case(db, case_id)
    doc = _document(db, case_id, document_id)
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.DOCUMENT_SCREENING_REQUESTED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            actor_id=actor.user_id,
            organization_id=case.organization_id,
            entity_type="candidate_document",
            entity_id=str(doc.id),
            case_id=case.id,
            ip_address=client_ip(request),
        ),
    )
    run = read_and_screen(
        db,
        request.app.state.document_storage,
        doc,
        RunTrigger.RERUN,
        requested_by=actor.user_id,
        **screening_options(settings),
    )
    if run is None:
        raise NotFoundError("Document has no stored version")
    return _runs_out(db, [run])[0]


@router.get("/screening/artifacts/{artifact_id}", response_class=Response)
def screening_artifact(
    case_id: uuid.UUID,
    artifact_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(_read),
    db: Session = Depends(get_db),
) -> Response:
    """A screening visual (overlay or heatmap), decrypted from storage for an authorised user.
    Never cached; every view is audited."""
    case = _case(db, case_id)
    art = db.get(DocumentScreeningArtifact, artifact_id)
    if art is None or art.case_id != case.id:
        raise NotFoundError("Artifact not found")
    data = request.app.state.document_storage.get(art.storage_key)
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.SCREENING_ARTIFACT_VIEWED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            actor_id=actor.user_id,
            organization_id=case.organization_id,
            entity_type="screening_artifact",
            entity_id=str(art.id),
            case_id=case.id,
            ip_address=client_ip(request),
            details={"kind": art.kind, "run_id": str(art.run_id)},
        ),
    )
    filename = f"screening-{art.kind.lower()}-p{art.page}.png"
    return Response(
        content=data,
        media_type=art.content_type,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{filename}"',
        },
    )
