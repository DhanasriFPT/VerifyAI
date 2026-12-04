"""Guides for the assistant: list, add a version, approve, retire (administrators)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from verifyai.core.errors import ConflictError, NotFoundError, UnprocessableError
from verifyai.db.session import commit_before_response, get_db
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.knowledge.ingest import (
    Guide,
    GuideError,
    check,
    make_key,
    parts,
    starter_guides,
)
from verifyai.modules.knowledge.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeOrigin,
    KnowledgeStatus,
)

router = APIRouter(
    prefix="/knowledge", tags=["knowledge"],
    dependencies=[Depends(commit_before_response, scope="function")],
)  # fmt: skip
_manage = Depends(require_permission(Permission.KNOWLEDGE_MANAGE))
_db = Depends(get_db)

Audience = Literal["CANDIDATE", "HR", "ANALYST", "AUDITOR", "ADMIN"]


class GuideIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    key: str | None = Field(
        default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,79}$",
        description="An existing guide's key adds a version of it.",
    )  # fmt: skip
    title: str = Field(min_length=3, max_length=160)
    category: str = Field(min_length=2, max_length=60)
    audiences: list[Audience] = Field(min_length=1, max_length=5)
    body: str = Field(min_length=20, max_length=20000)


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="The text that was read.")
    confirm: Literal[True]


class GuideOut(BaseModel):
    id: uuid.UUID
    key: str
    version_no: int
    title: str
    category: str
    audiences: list[str]
    body: str
    content_sha256: str
    origin: str
    status: KnowledgeStatus
    created_at: datetime
    approved_by_name: str | None
    approved_at: datetime | None


class ImportResult(BaseModel):
    added: int


def _audit(
    db: Session, actor: Principal, action: AuditAction, d: KnowledgeDocument, request: Request
) -> None:
    audit.record(
        db,
        AuditEvent(
            action=action, outcome=AuditOutcome.SUCCESS, actor_type=ActorType.USER,
            organization_id=actor.organization_id, actor_id=actor.user_id,
            entity_type="knowledge_document", entity_id=str(d.id), ip_address=client_ip(request),
            details={"document_key": d.document_key, "version_no": d.version_no,
                     "audiences": d.audiences, "content_sha256": d.content_sha256},
        ),
    )  # fmt: skip


def _out(db: Session, rows: list[KnowledgeDocument]) -> list[GuideOut]:
    ids = {r.approved_by for r in rows if r.approved_by}
    names: dict[Any, str] = {}
    if ids:
        found = db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        names = {r.id: r.full_name for r in found}
    return [
        GuideOut(
            id=r.id, key=r.document_key, version_no=r.version_no, title=r.title,
            category=r.category, audiences=r.audiences, body=r.body,
            content_sha256=r.content_sha256, origin=r.origin, status=KnowledgeStatus(r.status),
            created_at=r.created_at, approved_at=r.approved_at,
            approved_by_name=names.get(r.approved_by),
        )
        for r in rows
    ]  # fmt: skip


def _lock_key(db: Session, org: uuid.UUID, key: str) -> None:
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"verifyai.knowledge:{org}:{key}"},
    )


def _add(
    db: Session, actor: Principal, guide: Guide, origin: KnowledgeOrigin, request: Request
) -> KnowledgeDocument:
    check(guide)
    latest = db.execute(
        select(func.max(KnowledgeDocument.version_no)).where(
            KnowledgeDocument.document_key == guide.key
        )
    ).scalar()
    d = KnowledgeDocument(
        organization_id=actor.organization_id, document_key=guide.key,
        version_no=(latest or 0) + 1, title=guide.title, category=guide.category,
        audiences=list(guide.audiences), body=guide.body, content_sha256=guide.sha256,
        origin=origin.value, status=KnowledgeStatus.DRAFT.value, created_by=actor.user_id,
    )  # fmt: skip
    db.add(d)
    db.flush()
    for i, p in enumerate(parts(guide)):
        db.add(
            KnowledgeChunk(
                organization_id=actor.organization_id, document_id=d.id, chunk_index=i,
                heading=p.heading, chunk_text=p.text,
                search_text=f"{guide.title} {p.heading} {p.text}",
            )
        )  # fmt: skip
    db.flush()
    db.refresh(d)
    _audit(db, actor, AuditAction.KNOWLEDGE_ADDED, d, request)
    return d


def _get(db: Session, guide_id: uuid.UUID) -> KnowledgeDocument:
    d = db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.id == guide_id)
    ).scalar_one_or_none()
    if d is None:
        raise NotFoundError("Guide not found")
    _lock_key(db, d.organization_id, d.document_key)
    db.refresh(d)
    return d


@router.get("", response_model=list[GuideOut])
def list_guides(actor: Principal = _manage, db: Session = _db) -> list[GuideOut]:
    rows = db.execute(
        select(KnowledgeDocument)
        .where(KnowledgeDocument.organization_id == actor.organization_id)
        .order_by(KnowledgeDocument.title, KnowledgeDocument.version_no.desc())
        .limit(500)
    ).scalars()
    return _out(db, list(rows))


@router.post("/starter", response_model=ImportResult)
def add_starter_guides(
    request: Request, actor: Principal = _manage, db: Session = _db
) -> ImportResult:
    """Add the starter guides as drafts. A guide that was already added in this wording is left
    alone, whatever its status is now."""
    added = 0
    for guide in starter_guides():
        _lock_key(db, actor.organization_id, guide.key)
        known = db.execute(
            select(KnowledgeDocument.id).where(
                KnowledgeDocument.document_key == guide.key,
                KnowledgeDocument.content_sha256 == guide.sha256,
            )
        ).first()
        if known is None:
            _add(db, actor, guide, KnowledgeOrigin.STARTER, request)
            added += 1
    return ImportResult(added=added)


@router.post("", response_model=GuideOut, status_code=status.HTTP_201_CREATED)
def add_guide(
    body: GuideIn, request: Request, actor: Principal = _manage, db: Session = _db
) -> GuideOut:
    """Add a guide, or a new version of one, as a draft."""
    try:
        key = body.key or make_key(body.title)
        _lock_key(db, actor.organization_id, key)
        exists = db.execute(
            select(KnowledgeDocument.id).where(KnowledgeDocument.document_key == key).limit(1)
        ).first()
        if body.key and exists is None:
            raise NotFoundError("Guide not found")
        if not body.key and exists is not None:
            raise ConflictError("A guide with this title exists. Edit that one instead.")
        guide = Guide(
            key, body.title, body.category, tuple(dict.fromkeys(body.audiences)), body.body
        )
        d = _add(db, actor, guide, KnowledgeOrigin.ORGANIZATION, request)
    except GuideError as exc:
        raise UnprocessableError(str(exc), extra={"field": "body"}) from exc
    return _out(db, [d])[0]


@router.post("/{guide_id}/approve", response_model=GuideOut)
def approve_guide(
    guide_id: uuid.UUID, body: ApproveIn, request: Request,
    actor: Principal = _manage, db: Session = _db,
) -> GuideOut:  # fmt: skip
    """Let the assistant use this version. An earlier approved version is retired."""
    d = _get(db, guide_id)
    if d.status != KnowledgeStatus.DRAFT:
        raise ConflictError("Only a draft can be approved.")
    if d.content_sha256 != body.content_sha256:
        raise ConflictError("The text you read is not this version. Reload and try again.")
    now = datetime.now(UTC)
    previous = db.execute(
        select(KnowledgeDocument).where(
            KnowledgeDocument.document_key == d.document_key,
            KnowledgeDocument.status == KnowledgeStatus.APPROVED.value,
        )
    ).scalar_one_or_none()
    if previous is not None:
        if previous.version_no > d.version_no:
            raise ConflictError("A newer version is already approved.")
        _retire(previous, actor, now)
        db.flush()  # only one version may be approved at a time
        _audit(db, actor, AuditAction.KNOWLEDGE_RETIRED, previous, request)
    d.status = KnowledgeStatus.APPROVED.value
    d.approved_by, d.approved_at = actor.user_id, now
    db.flush()
    _audit(db, actor, AuditAction.KNOWLEDGE_APPROVED, d, request)
    return _out(db, [d])[0]


def _retire(d: KnowledgeDocument, actor: Principal, now: datetime) -> None:
    d.status = KnowledgeStatus.RETIRED.value
    d.retired_by, d.retired_at = actor.user_id, now


@router.post("/{guide_id}/retire", response_model=GuideOut)
def retire_guide(
    guide_id: uuid.UUID, request: Request, actor: Principal = _manage, db: Session = _db
) -> GuideOut:
    """Stop using a guide, or put a draft aside. The text is kept."""
    d = _get(db, guide_id)
    if d.status == KnowledgeStatus.RETIRED:
        raise ConflictError("This guide is already retired.")
    _retire(d, actor, datetime.now(UTC))
    db.flush()
    _audit(db, actor, AuditAction.KNOWLEDGE_RETIRED, d, request)
    return _out(db, [d])[0]
