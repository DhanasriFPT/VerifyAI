"""Run the agents for a case and read their results.

* Reading requires ``discrepancies:read`` (Admin, Analyst, Auditor).
* Running and retrying require ``reviews:manage`` and being an administrator or the case's
  assigned analyst, plus active candidate consent.
* With automatic analysis on, the system also runs them: after the documents are read (early
  results from values nobody has checked yet, marked ``provisional``) and after each comparison.
* Agents never change the case: no status, outcome, finding or decision is touched here.
* Audit details carry ids, codes and counts only - never compared values.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Iterable
from dataclasses import replace
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.errors import ConflictError, InvalidStateError, PermissionDeniedError
from verifyai.modules.agents.base import AgentFinding, AgentResult
from verifyai.modules.agents.domain import (
    AGENT_NAMES,
    AgentStatus,
    AgentType,
    FindingLabel,
    RunTrigger,
    downstream,
)
from verifyai.modules.agents.history import AgentHistory, history
from verifyai.modules.agents.models import AgentEvidence, AgentFindingRecord, AgentRun
from verifyai.modules.agents.orchestrator import Decision, Execution, Registry, execute, plan
from verifyai.modules.agents.readings import DocumentReading, load_readings
from verifyai.modules.agents.schemas import (
    AgentAnalysis,
    AgentEvidenceOut,
    AgentFindingOut,
    AgentOut,
    AgentRunOut,
)
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.service import ConsentRequiredError, active_consent
from verifyai.modules.cases.domain import CaseStatus
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.discrepancies.evidence import (
    digest,
    load_case_evidence,
    unchecked_fields,
)
from verifyai.modules.discrepancies.models import ComparisonRun, Discrepancy
from verifyai.modules.discrepancies.rules import CaseEvidence, EvidenceRef, EvidenceSource
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.service import _case, can_review

logger = logging.getLogger("verifyai.agents")

RUNNABLE = frozenset(
    {CaseStatus.EXTRACTION_REVIEW, CaseStatus.PRELIMINARY_REVIEW, CaseStatus.ANALYST_REVIEW}
)
# Extracted values count as checked once a person completed extraction review.
REVIEWED = frozenset(
    {
        CaseStatus.PRELIMINARY_REVIEW,
        CaseStatus.CLARIFICATION_REQUIRED,
        CaseStatus.ANALYST_REVIEW,
        CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION,
        CaseStatus.PRELIMINARY_REVIEW_COMPLETED,
    }
)
NOTHING_TO_RUN = "No agent can run yet: the extracted values must be checked first."

Details = dict[uuid.UUID, list[tuple[AgentFindingRecord, list[AgentEvidence]]]]


def _reviewed(case: BgvCase) -> bool:
    return CaseStatus(case.status) in REVIEWED


def _event(
    actor: Principal | None, action: AuditAction, case_id: uuid.UUID, ip: str | None,
    details: dict[str, Any], *, org: uuid.UUID | None = None,
    actor_type: ActorType = ActorType.USER,
    outcome: AuditOutcome = AuditOutcome.SUCCESS, entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None,
) -> AuditEvent:  # fmt: skip
    return AuditEvent(
        action=action, outcome=outcome, actor_type=actor_type,
        organization_id=org or (actor.organization_id if actor else None),
        actor_id=actor.user_id if actor and actor_type == ActorType.USER else None,
        entity_type=entity_type, entity_id=str(entity_id or case_id), case_id=case_id,
        ip_address=ip, details=details,
    )  # fmt: skip


def input_digest(db: Session, case_id: uuid.UUID) -> str:
    """For checked values only."""
    return _input(db, case_id)[2]


def _early(case: BgvCase, auto: bool) -> bool:
    """Whether agents now work with values that nobody has checked yet."""
    return auto and not _reviewed(case)


def _comparison_id(db: Session, case_id: uuid.UUID) -> uuid.UUID | None:
    return db.execute(
        select(ComparisonRun.id)
        .where(ComparisonRun.case_id == case_id)
        .order_by(ComparisonRun.run_no.desc())
        .limit(1)
    ).scalar_one_or_none()


Links = dict[tuple[str | None, str | None, str | None, str], uuid.UUID]


def _links(db: Session, case_id: uuid.UUID) -> Links:
    """The comparison findings (which carry the human decisions), by what they say."""
    rows = db.execute(
        select(Discrepancy).where(Discrepancy.run_id == _comparison_id(db, case_id))
    ).scalars()
    return {(d.subject_type, d.subject_id, d.field_name, d.explanation): d.id for d in rows}


def _input(
    db: Session, case_id: uuid.UUID, *, early: bool = False
) -> tuple[CaseEvidence, tuple[DocumentReading, ...], str]:
    """What the agents look at, and a digest that changes whenever it changes."""
    ev = load_case_evidence(db, case_id, date.today(), include_pending=early)
    readings = load_readings(db, case_id)
    # Today's date is not case information: results do not go out of date overnight.
    parts = [digest(replace(ev, today=date(2000, 1, 1)))]
    parts += [f"{r.version_id}:{r.analysis_id}" for r in readings]
    # Findings link to the latest comparison's rows, so a new comparison needs a new analysis.
    parts.append(str(_comparison_id(db, case_id)))
    return ev, readings, hashlib.sha256("|".join(parts).encode()).hexdigest()


def _latest(db: Session, case_id: uuid.UUID) -> dict[AgentType, AgentRun]:
    rows = db.execute(
        select(AgentRun).where(AgentRun.case_id == case_id).order_by(AgentRun.analysis_no)
    ).scalars()
    return {AgentType(r.agent_type): r for r in rows}


def _details(db: Session, runs: Iterable[AgentRun]) -> Details:
    out: Details = {r.id: [] for r in runs}
    findings = list(
        db.execute(
            select(AgentFindingRecord)
            .where(AgentFindingRecord.run_id.in_(list(out)))
            .order_by(AgentFindingRecord.position)
        ).scalars()
    )
    evidence: dict[uuid.UUID, list[AgentEvidence]] = {f.id: [] for f in findings}
    for e in db.execute(
        select(AgentEvidence)
        .where(AgentEvidence.finding_id.in_(list(evidence)))
        .order_by(AgentEvidence.position)
    ).scalars():
        evidence[e.finding_id].append(e)
    for f in findings:
        out[f.run_id].append((f, evidence[f.id]))
    return out


# --- reading ---------------------------------------------------------------------------------


def _run_out(run: AgentRun, details: Details, current: str) -> AgentRunOut:
    return AgentRunOut(
        id=run.id, analysis_no=run.analysis_no, status=AgentStatus(run.status),
        summary=run.summary, output=run.output, error=run.error,
        agent_version=run.agent_version, model=run.model, started_at=run.started_at,
        completed_at=run.completed_at, provisional=run.provisional,
        outdated=run.input_digest != current,
        findings=[
            AgentFindingOut(
                id=f.id, check=f.check_code, label=FindingLabel(f.label),
                field_name=f.field_name, subject_type=f.subject_type, subject_id=f.subject_id,
                explanation=f.explanation, recommendation=f.recommendation,
                confidence=f.confidence, discrepancy_id=f.discrepancy_id,
                evidence=[
                    AgentEvidenceOut(
                        source=e.source, label=e.label, value=e.value, reference=e.reference
                    )
                    for e in evidence
                ],
            )
            for f, evidence in details[run.id]
        ],
    )  # fmt: skip


def _view(
    db: Session, actor: Principal, case: BgvCase, registry: Registry, auto: bool
) -> AgentAnalysis:
    early = _early(case, auto)
    ev, _readings, current = _input(db, case.id, early=early)
    latest = _latest(db, case.id)
    details = _details(db, latest.values())
    can_act = (
        bool(registry)
        and can_review(actor, case)
        and CaseStatus(case.status) in RUNNABLE
        and active_consent(db, case.id) is not None
    )
    steps = plan(ev, values_reviewed=early or _reviewed(case))
    agents = []
    for step in steps:
        run = latest.get(step.agent)
        can_retry = (
            can_act
            and step.agent in registry
            and step.decision is not Decision.WAITING_FOR_REVIEW
            and run is not None
            and run.status == AgentStatus.ERROR.value
            and run.input_digest == current
        )
        agents.append(
            AgentOut(
                agent=step.agent, name=AGENT_NAMES[step.agent],
                available=step.agent in registry, decision=step.decision, reason=step.reason,
                can_retry=can_retry, run=_run_out(run, details, current) if run else None,
            )
        )  # fmt: skip
    can_run = can_act and any(
        s.agent in registry and s.decision is not Decision.WAITING_FOR_REVIEW for s in steps
    )
    return AgentAnalysis(
        can_run=can_run, agents=agents, values_unchecked=bool(unchecked_fields(db, case.id))
    )


def analysis(
    db: Session, actor: Principal, case_id: uuid.UUID, registry: Registry, ip: str | None,
    auto: bool,
) -> AgentAnalysis:  # fmt: skip
    case = _case(db, case_id)
    view = _view(db, actor, case, registry, auto)
    audit.record(
        db,
        _event(actor, AuditAction.AGENT_ANALYSIS_VIEWED, case.id, ip,
               {"runs": [str(a.run.id) for a in view.agents if a.run]}),
    )  # fmt: skip
    return view


def case_history(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None
) -> AgentHistory:
    case = _case(db, case_id)
    audit.record(
        db, _event(actor, AuditAction.AGENT_ANALYSIS_VIEWED, case.id, ip, {"view": "history"})
    )
    return history(db, case.id)


# --- running ---------------------------------------------------------------------------------


def _store(
    db: Session, actor: Principal | None, case: BgvCase, x: Execution, analysis_no: int,
    input_digest: str, trigger: RunTrigger, result: AgentResult, links: Links, provisional: bool,
) -> AgentRun:  # fmt: skip
    owner = {"organization_id": case.organization_id, "case_id": case.id}
    run = AgentRun(
        **owner, analysis_no=analysis_no, agent_type=x.agent.value, agent_version=x.version,
        model=x.model, status=result.status.value, summary=result.summary,
        output=dict(result.output), error=result.error, input_digest=input_digest,
        trigger=trigger.value, triggered_by=actor.user_id if actor else None,
        started_at=x.started_at, completed_at=x.completed_at, provisional=provisional,
    )  # fmt: skip
    db.add(run)
    db.flush()
    for i, f in enumerate(result.findings):
        row = AgentFindingRecord(
            **owner, run_id=run.id, position=i, check_code=f.check, label=f.label.value,
            field_name=f.field_name, subject_type=f.subject_type, subject_id=f.subject_id,
            explanation=f.explanation, recommendation=f.recommendation,
            confidence=f.confidence,
            discrepancy_id=links.get(
                (f.subject_type, f.subject_id, f.field_name, f.explanation)
            ),
        )  # fmt: skip
        db.add(row)
        db.flush()
        for j, e in enumerate(f.evidence):
            ref = {k: v for k, v in e.as_dict().items() if v is not None}
            for key in ("source", "label", "value"):
                ref.pop(key, None)
            db.add(
                AgentEvidence(
                    **owner, finding_id=row.id, position=j, source=e.source.value,
                    label=e.label, value=e.value, reference=ref,
                )
            )  # fmt: skip
    db.flush()
    return run


def _persist(
    db: Session, actor: Principal | None, case: BgvCase, executions: list[Execution],
    input_digest: str, trigger: RunTrigger, ip: str | None, provisional: bool,
) -> None:  # fmt: skip
    last = db.execute(
        select(func.max(AgentRun.analysis_no)).where(AgentRun.case_id == case.id)
    ).scalar()
    no = (last or 0) + 1
    links = _links(db, case.id)
    for x in executions:
        result = x.result
        try:
            with db.begin_nested():
                run = _store(
                    db, actor, case, x, no, input_digest, trigger, result, links, provisional
                )
        except Exception as exc:
            # One agent's result could not be saved: record that, keep the others.
            logger.error(
                "agent_result_not_saved",
                extra={"agent": x.agent.value, "error": type(exc).__name__},
            )
            result = AgentResult(
                AgentStatus.ERROR,
                "This agent's result could not be saved. It can be retried.",
                error=type(exc).__name__,
            )
            run = _store(
                db, actor, case, x, no, input_digest, trigger, result, links, provisional
            )
        labels: dict[str, int] = {}
        for f in result.findings:
            labels[f.label.value] = labels.get(f.label.value, 0) + 1
        refs = {e.document_id for f in result.findings for e in f.evidence if e.document_id}
        failed = result.status is AgentStatus.ERROR
        audit.record(
            db,
            _event(actor, AuditAction.AGENT_RUN, case.id, ip,
                   {"agent": x.agent.value, "analysis_no": no, "trigger": trigger.value,
                    "status": result.status.value, "error": result.error,
                    "agent_version": x.version, "model": x.model,
                    "input_digest": input_digest, "findings": labels,
                    "document_ids": sorted(refs), "provisional": provisional,
                    "requested_by": str(actor.user_id) if actor else "system",
                    "started_at": x.started_at.isoformat(),
                    "completed_at": x.completed_at.isoformat()},
                   org=case.organization_id, actor_type=ActorType.AI,
                   entity_type="ai_agent_run", entity_id=run.id,
                   outcome=AuditOutcome.FAILURE if failed else AuditOutcome.SUCCESS),
        )  # fmt: skip


def _open(
    db: Session, actor: Principal, case_id: uuid.UUID, registry: Registry, ip: str | None,
    attempted: str,
) -> BgvCase:  # fmt: skip
    case = _case(db, case_id, lock=True)  # one analysis at a time per case
    if not can_review(actor, case):
        audit.record(
            db,
            _event(actor, AuditAction.PERMISSION_DENIED, case.id, ip,
                   {"attempted": attempted, "rule": "assigned_analyst_or_admin"},
                   outcome=AuditOutcome.DENIED),
        )  # fmt: skip
        db.commit()  # keep the denial audit although the request fails
        raise PermissionDeniedError(
            "Only the case's assigned analyst or an administrator can run the AI analysis"
        )
    if CaseStatus(case.status) not in RUNNABLE:
        raise InvalidStateError("The AI analysis can only run while the case is being reviewed.")
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError(
            "The candidate's consent is not active, so their information cannot be analysed."
        )
    if not registry:
        raise InvalidStateError("No analysis agents are available yet.")
    return case


def run_analysis(
    db: Session, actor: Principal, case_id: uuid.UUID, registry: Registry, ip: str | None,
    auto: bool,
) -> AgentAnalysis:  # fmt: skip
    case = _open(db, actor, case_id, registry, ip, "run_agent_analysis")
    early = _early(case, auto)
    ev, readings, current = _input(db, case.id, early=early)
    executions = execute(
        registry, case.id, ev, values_reviewed=early or _reviewed(case), readings=readings
    )
    if not executions:
        raise InvalidStateError(NOTHING_TO_RUN)
    _persist(
        db, actor, case, executions, current, RunTrigger.RUN, ip, provisional=not _reviewed(case)
    )
    return _view(db, actor, case, registry, auto)


def run_automatic(db: Session, case_id: uuid.UUID, registry: Registry) -> bool:
    """Run the agents as the system. Nothing happens without consent, in another stage of the
    case, or when the results are already up to date. A failure is logged and never undoes or
    blocks the work that came before (reading the documents, the comparison)."""
    try:
        with db.begin_nested():
            return _run_automatic(db, case_id, registry)
    except Exception as exc:
        # Class name only: an exception message may quote candidate data.
        logger.error("automatic_analysis_failed", extra={"error": type(exc).__name__})
        return False


def _run_automatic(db: Session, case_id: uuid.UUID, registry: Registry) -> bool:
    case = _case(db, case_id, lock=True)
    if (
        not registry
        or CaseStatus(case.status) not in RUNNABLE
        or active_consent(db, case.id) is None
    ):
        return False
    early = _early(case, True)
    ev, readings, current = _input(db, case.id, early=early)
    latest = _latest(db, case.id)
    if latest and all(r.input_digest == current for r in latest.values()):
        return False
    executions = execute(registry, case.id, ev, values_reviewed=True, readings=readings)
    _persist(db, None, case, executions, current, RunTrigger.AUTO, None, provisional=early)
    return True


def _restore(db: Session, runs: dict[AgentType, AgentRun]) -> dict[AgentType, AgentResult]:
    """Stored results, as the agents that use them expect to receive them."""
    details = _details(db, runs.values())
    out = {}
    for agent, run in runs.items():
        findings = tuple(
            AgentFinding(
                check=f.check_code, label=FindingLabel(f.label), explanation=f.explanation,
                evidence=tuple(
                    EvidenceRef(
                        source=EvidenceSource(e.source), label=e.label, value=e.value,
                        **e.reference,
                    )
                    for e in evidence
                ),
                field_name=f.field_name, subject_type=f.subject_type, subject_id=f.subject_id,
                recommendation=f.recommendation, confidence=f.confidence,
                discrepancy_id=f.discrepancy_id,
            )
            for f, evidence in details[run.id]
        )  # fmt: skip
        out[agent] = AgentResult(
            AgentStatus(run.status), run.summary, findings, run.output, run.error
        )
    return out


def retry(
    db: Session, actor: Principal, case_id: uuid.UUID, agent: AgentType, registry: Registry,
    ip: str | None, auto: bool,
) -> AgentAnalysis:  # fmt: skip
    """Run a failed agent again, and the agents that use its result. Others keep theirs."""
    case = _open(db, actor, case_id, registry, ip, "retry_agent")
    runs = _latest(db, case.id)
    previous = runs.get(agent)
    if agent not in registry or previous is None or previous.status != AgentStatus.ERROR.value:
        raise InvalidStateError("Only an agent that ended with an error can be retried.")
    early = _early(case, auto)
    ev, readings, current = _input(db, case.id, early=early)
    again = downstream(agent)
    keep = {a: r for a, r in runs.items() if a not in again}
    if any(r.input_digest != current for r in (previous, *keep.values())):
        raise ConflictError(
            "The case information has changed since the last analysis. Run the full analysis again."
        )
    executions = execute(
        registry, case.id, ev, values_reviewed=early or _reviewed(case), only=again,
        earlier=_restore(db, keep), readings=readings,
    )  # fmt: skip
    if not executions:
        raise InvalidStateError(NOTHING_TO_RUN)
    _persist(
        db, actor, case, executions, current, RunTrigger.RETRY, ip, provisional=not _reviewed(case)
    )
    return _view(db, actor, case, registry, auto)
