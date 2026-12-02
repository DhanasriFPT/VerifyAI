"""Candidate records within the caller's organization (RLS enforces the tenant boundary)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from verifyai.core.errors import ConflictError, NotFoundError
from verifyai.core.pagination import decode_cursor, encode_cursor
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidates.schemas import (
    CandidateCaseSummary,
    CandidateCreate,
    CandidateDetail,
    CandidateListItem,
    CandidateOut,
    CandidatePage,
    ExternalLinkOut,
)
from verifyai.modules.cases.codes import next_code
from verifyai.modules.cases.domain import CLOSED, CaseStatus
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations.models import ExternalCandidateMapping, Provider

CANDIDATE_PREFIX = "CAND-"


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def create_candidate(
    db: Session, actor: Principal, body: CandidateCreate, ip: str | None
) -> CandidateOut:
    candidate = Candidate(
        organization_id=actor.organization_id,
        candidate_code=next_code(
            db, actor.organization_id, Candidate.candidate_code, Candidate.organization_id,
            CANDIDATE_PREFIX,
        ),
        full_name=body.full_name,
        email=body.email.strip().lower(),
        phone=body.phone,
        position=body.position,
        department=body.department,
        location=body.location,
        expected_joining_date=body.expected_joining_date,
        created_by=actor.user_id,
    )  # fmt: skip
    db.add(candidate)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        raise ConflictError("A candidate with this email already exists") from exc
    db.refresh(candidate)
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.CANDIDATE_CREATED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="candidate",
            entity_id=str(candidate.id),
            ip_address=ip,
            # Field names only - never the personal data itself.
            details={
                "candidate_code": candidate.candidate_code,
                "fields": sorted(k for k, v in body.model_dump().items() if v is not None),
            },
        ),
    )
    return CandidateOut.model_validate(candidate, from_attributes=True)


def list_candidates(db: Session, limit: int, cursor: str | None, q: str | None) -> CandidatePage:
    latest_status = (
        select(BgvCase.status)
        .where(BgvCase.candidate_id == Candidate.id)
        .order_by(BgvCase.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    case_count = select(func.count()).where(BgvCase.candidate_id == Candidate.id).scalar_subquery()
    stmt = (
        select(
            Candidate,
            case_count.label("case_count"),
            latest_status.label("latest"),
            ExternalCandidateMapping,
        )
        .outerjoin(
            ExternalCandidateMapping,
            and_(
                ExternalCandidateMapping.candidate_id == Candidate.id,
                ExternalCandidateMapping.provider == Provider.ZOHO_PEOPLE.value,
            ),
        )
        .order_by(Candidate.created_at.desc(), Candidate.id.desc())
        .limit(limit + 1)
    )
    if q and q.strip():
        like = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                Candidate.full_name.ilike(like, escape="\\"),
                Candidate.email.ilike(like, escape="\\"),
                Candidate.candidate_code.ilike(like, escape="\\"),
            )
        )
    if cursor:
        created_raw, id_raw = decode_cursor(cursor)
        created, cid = datetime.fromisoformat(str(created_raw)), uuid.UUID(str(id_raw))
        stmt = stmt.where(
            or_(
                Candidate.created_at < created,
                and_(Candidate.created_at == created, Candidate.id < cid),
            )
        )
    rows = list(db.execute(stmt))
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1][0]
        next_cursor = encode_cursor([last.created_at.isoformat(), str(last.id)])
    items = [
        CandidateListItem(
            id=c.id,
            candidate_code=c.candidate_code,
            full_name=c.full_name,
            email=c.email,
            position=c.position,
            department=c.department,
            location=c.location,
            case_count=count,
            latest_case_status=latest,
            created_at=c.created_at,
            zoho=_link_out(link) if link is not None else None,
        )
        for c, count, latest, link in rows
    ]
    return CandidatePage(items=items, next_cursor=next_cursor)


def _link_out(x: ExternalCandidateMapping) -> ExternalLinkOut:
    return ExternalLinkOut(
        provider=x.provider,
        external_employee_id=x.external_employee_id,
        link_method=x.link_method,
        last_result=x.last_result,
        last_synced_at=x.last_synced_at,
    )


def get_candidate(
    db: Session, actor: Principal, candidate_id: uuid.UUID, ip: str | None
) -> CandidateDetail:
    candidate = db.get(Candidate, candidate_id)  # other tenants' rows are invisible -> 404
    if candidate is None:
        raise NotFoundError("Candidate not found")
    cases = db.execute(
        select(BgvCase)
        .where(BgvCase.candidate_id == candidate.id)
        .order_by(BgvCase.created_at.desc())
    ).scalars()
    # Viewing personal data is an access event.
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.CANDIDATE_VIEWED,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="candidate",
            entity_id=str(candidate.id),
            ip_address=ip,
        ),
    )
    return CandidateDetail(
        **CandidateOut.model_validate(candidate, from_attributes=True).model_dump(),
        cases=[
            CandidateCaseSummary.model_validate(c, from_attributes=True).model_copy(
                update={"open": CaseStatus(c.status) not in CLOSED}
            )
            for c in cases
        ],
        can_manage=Permission.CASES_MANAGE in actor.permissions,
        external_links=[
            _link_out(x)
            for x in db.execute(
                select(ExternalCandidateMapping).where(
                    ExternalCandidateMapping.candidate_id == candidate.id
                )
            ).scalars()
        ],
    )
