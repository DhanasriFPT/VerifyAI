"""Case assistant service: the security chain, retrieval, grounded generation and storage.

Chain for every question (each refusal is audited):
  1. authenticated staff session ............... router (protected router + current_principal)
  2. organisation ............................. RLS tenant context; the case must belong to it
  3. role ..................................... ``assistant:use``
  4. case permission .......................... the case's assigned analyst or an administrator
  5. retrieve authorised evidence ............. only this case's evidence (retrieval.build_chunks)
  6. grounded response ........................ every claim cites retrieved evidence

The question and the answer are stored (write-once). The audit log records ids, intent, status
and counts - never the question or answer text.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.ai.gateway import AIGateway
from verifyai.ai.language_policy import is_judgement_request
from verifyai.core.errors import NotFoundError, PermissionDeniedError, TooManyRequestsError
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.modules.assistant.answering import REFUSAL, Answer, answer
from verifyai.modules.assistant.models import AssistantInteraction
from verifyai.modules.assistant.retrieval import Chunk, Intent, build_chunks, retrieve
from verifyai.modules.assistant.schemas import (
    AskRequest,
    AssistantAnswer,
    ClaimOut,
    EvidenceCitation,
)
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.service import ConsentRequiredError, active_consent
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission, RoleCode
from verifyai.modules.identity.service import Principal

HISTORY_LIMIT = 20


def _event(
    actor: Principal, action: AuditAction, case_id: uuid.UUID, ip: str | None,
    details: dict[str, Any], outcome: AuditOutcome = AuditOutcome.SUCCESS,
    entity_id: uuid.UUID | None = None,
) -> AuditEvent:  # fmt: skip
    return AuditEvent(
        action=action, outcome=outcome, actor_type=ActorType.USER,
        organization_id=actor.organization_id, actor_id=actor.user_id,
        entity_type="assistant_interaction" if entity_id else "bgv_case",
        entity_id=str(entity_id or case_id), case_id=case_id, ip_address=ip, details=details,
    )  # fmt: skip


def _deny(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None, step: str) -> None:
    audit.record(
        db,
        _event(actor, AuditAction.PERMISSION_DENIED, case_id, ip,
               {"attempted": "assistant_ask", "rule": step}, AuditOutcome.DENIED),
    )  # fmt: skip
    db.commit()  # keep the denial audit although the request fails
    raise PermissionDeniedError(
        "Only the case's assigned analyst or an administrator can use the assistant for this case"
    )


def authorise(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None) -> BgvCase:
    """Steps 2-4 of the chain. Returns the case the caller may ask about."""
    case = db.execute(select(BgvCase).where(BgvCase.id == case_id)).scalar_one_or_none()
    # Other organisations' cases are invisible under RLS; the explicit check is defence in depth.
    if case is None or case.organization_id != actor.organization_id:
        raise NotFoundError("Case not found")
    if Permission.ASSISTANT_USE not in actor.permissions:
        _deny(db, actor, case.id, ip, "role")
    if RoleCode.ADMIN.value not in actor.roles and actor.user_id != case.assigned_analyst_id:
        _deny(db, actor, case.id, ip, "case_permission")
    return case


def _out(row: AssistantInteraction, name: str | None) -> AssistantAnswer:
    a = row.answer
    return AssistantAnswer(
        id=row.id, question=row.question, status=row.status,
        intent=row.intent, message=a["message"],
        claims=[ClaimOut.model_validate(c) for c in a["claims"]],
        generated_by=row.source,
        model=f"{row.provider}:{row.model_id}", prompt_version=row.prompt_version,
        dropped_claims=row.dropped_claims, asked_by_name=name, created_at=row.created_at,
    )  # fmt: skip


def ask(
    db: Session, actor: Principal, case_id: uuid.UUID, body: AskRequest, ip: str | None,
    gateway: AIGateway, limiter: SlidingWindowLimiter,
) -> AssistantAnswer:  # fmt: skip
    case = authorise(db, actor, case_id, ip)
    if not limiter.hit(str(actor.user_id)):
        raise TooManyRequestsError("Too many questions. Wait a few minutes and try again.")
    question = body.question
    if is_judgement_request(question):
        result = Answer("REFUSED", (), REFUSAL, "NONE", "none", "none", "case-assistant-v1", None)
        intent, retrieved = Intent.GENERAL, list[Chunk]()
    else:
        if active_consent(db, case.id) is None:
            raise ConsentRequiredError(
                "The candidate's consent is not active, so their evidence cannot be processed."
            )
        chunks = build_chunks(db, case)
        intent, retrieved = retrieve(question, chunks, body.discrepancy_id)
        result = answer(gateway, question, intent, retrieved)
    claims: list[dict[str, Any]] = [
        {"text": c.text,
         "evidence": [EvidenceCitation(id=e.id, kind=e.kind.value, label=e.label,
                                       document_id=e.document_id, field_id=e.field_id,
                                       discrepancy_id=e.discrepancy_id).model_dump()
                      for e in c.evidence]}
        for c in result.claims
    ]  # fmt: skip
    cited = sorted({e["id"] for c in claims for e in c["evidence"]})
    row = AssistantInteraction(
        organization_id=case.organization_id, case_id=case.id, user_id=actor.user_id,
        question=question, intent=intent.value, status=result.status,
        answer={"message": result.message, "claims": claims},
        retrieved_ids=[c.id for c in retrieved], cited_ids=cited, source=result.source,
        provider=result.provider, model_id=result.model_id, prompt_version=result.prompt_version,
        input_sha256=result.input_sha256, dropped_claims=result.dropped_claims,
        fallback_reason=result.fallback_reason,
    )  # fmt: skip
    db.add(row)
    db.flush()
    db.refresh(row)
    audit.record(
        db,
        _event(actor, AuditAction.ASSISTANT_ANSWERED, case.id, ip,
               {"interaction_id": str(row.id), "intent": intent.value, "status": result.status,
                "claims": len(claims), "evidence_cited": len(cited),
                "retrieved": len(retrieved), "dropped_claims": result.dropped_claims,
                "source": result.source},
               entity_id=row.id),
    )  # fmt: skip
    name = db.execute(select(User.full_name).where(User.id == actor.user_id)).scalar()
    return _out(row, name)


def history(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None
) -> list[AssistantAnswer]:
    case = authorise(db, actor, case_id, ip)
    rows = list(
        db.execute(
            select(AssistantInteraction, User.full_name)
            .join(User, User.id == AssistantInteraction.user_id)
            .where(AssistantInteraction.case_id == case.id)
            .order_by(AssistantInteraction.created_at.desc())
            .limit(HISTORY_LIMIT)
        ).all()
    )
    return [_out(r, n) for r, n in rows]
