from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.pagination import decode_cursor, encode_cursor
from verifyai.db.session import get_db
from verifyai.modules.audit import service
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/audit-logs", tags=["audit"])


class AuditLogOut(BaseModel):
    id: uuid.UUID
    seq: int
    occurred_at: datetime
    actor_type: str
    actor_id: uuid.UUID | None
    action: str
    entity_type: str | None
    entity_id: str | None
    case_id: uuid.UUID | None
    outcome: str
    request_id: str | None
    details: dict[str, Any]


class AuditLogPage(BaseModel):
    items: list[AuditLogOut]
    next_cursor: str | None


class ChainVerificationOut(BaseModel):
    valid: bool
    checked: int
    first_broken_seq: int | None


@router.get("", response_model=AuditLogPage)
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None, max_length=256),
    action: str | None = Query(default=None, max_length=64),
    _: Principal = Depends(require_permission(Permission.AUDIT_READ)),
    db: Session = Depends(get_db),
) -> AuditLogPage:
    stmt = select(AuditLog).order_by(AuditLog.seq.desc()).limit(limit + 1)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if cursor:
        (before_seq,) = decode_cursor(cursor)
        stmt = stmt.where(AuditLog.seq < int(before_seq))
    rows = list(db.execute(stmt).scalars())
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor([rows[-1].seq])
    return AuditLogPage(
        items=[AuditLogOut.model_validate(r, from_attributes=True) for r in rows],
        next_cursor=next_cursor,
    )


@router.get("/verify", response_model=ChainVerificationOut)
def verify_audit_chain(
    request: Request,
    principal: Principal = Depends(require_permission(Permission.AUDIT_READ)),
    db: Session = Depends(get_db),
) -> ChainVerificationOut:
    result = service.verify_chain(db)
    service.record(
        db,
        AuditEvent(
            action=AuditAction.AUDIT_CHAIN_VERIFIED,
            outcome=AuditOutcome.SUCCESS if result.valid else AuditOutcome.FAILURE,
            actor_type=ActorType.USER,
            organization_id=principal.organization_id,
            actor_id=principal.user_id,
            ip_address=client_ip(request),
            details={"checked": result.checked, "first_broken_seq": result.first_broken_seq},
        ),
    )
    return ChainVerificationOut(
        valid=result.valid, checked=result.checked, first_broken_seq=result.first_broken_seq
    )
