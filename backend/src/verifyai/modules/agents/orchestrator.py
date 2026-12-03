"""BGV Orchestrator: look at the evidence, decide which agents are needed, run them in order.

Pure logic (no database). Each agent fails on its own: an exception becomes an ERROR result for
that agent and the others continue where they can.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from verifyai.modules.agents.base import Agent, AgentContext, AgentResult, check_result
from verifyai.modules.agents.domain import (
    AGENT_NAMES,
    CHECK_AGENTS,
    PIPELINE,
    AgentStatus,
    AgentType,
)
from verifyai.modules.agents.readings import DocumentReading
from verifyai.modules.cases.domain import EvidenceType
from verifyai.modules.discrepancies.rules import (
    EDUCATION_DOC_TYPES,
    EMPLOYMENT_DOC_TYPES,
    SUPPLEMENTARY_DOC_TYPES,
    CaseEvidence,
    DocEvidence,
)

logger = logging.getLogger("verifyai.agents")

Registry = Mapping[AgentType, Agent]


class Decision(StrEnum):
    RUN = "RUN"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    WAITING_FOR_REVIEW = "WAITING_FOR_REVIEW"  # extracted values not yet checked by a person


@dataclass(frozen=True)
class PlanStep:
    agent: AgentType
    decision: Decision
    reason: str


@dataclass(frozen=True)
class Execution:
    agent: AgentType
    result: AgentResult
    version: str
    model: str | None
    started_at: datetime
    completed_at: datetime


_EDUCATION_FIELDS = ("degree", "institution", "university", "graduationYear")
_EMPLOYMENT_FIELDS = ("employerName", "designation", "startDate", "endDate")


def _has_documents(
    ev: CaseEvidence, types: tuple[EvidenceType, ...], resume_fields: tuple[str, ...]
) -> bool:
    def relevant(d: DocEvidence) -> bool:
        if not d.usable or d.document_type not in types:
            return False
        # A resume counts only for what it actually states.
        return d.document_type not in SUPPLEMENTARY_DOC_TYPES or any(
            d.get(f) for f in resume_fields
        )

    return any(relevant(d) for d in ev.documents)


def _missing(agent: AgentType, ev: CaseEvidence) -> str | None:
    """Why the agent has nothing to work with (None: it has evidence)."""
    if agent is AgentType.DOCUMENT and not ev.documents:
        return "No documents were submitted."
    if agent is AgentType.IDENTITY:
        if ev.profile is None:
            return "The candidate's personal details are missing."
        if not any(
            d.usable and (d.get("candidateName") or d.get("dateOfBirth")) for d in ev.documents
        ):
            return "No readable document states a name or date of birth."
    if agent is AgentType.EDUCATION:
        if not ev.educations:
            return "The candidate did not enter any education."
        if not _has_documents(ev, EDUCATION_DOC_TYPES, _EDUCATION_FIELDS):
            return "No readable education documents were submitted."
    if agent is AgentType.EMPLOYMENT:
        if not ev.employments:
            return "The candidate did not enter any employment."
        if not _has_documents(ev, EMPLOYMENT_DOC_TYPES, _EMPLOYMENT_FIELDS):
            return "No readable employment documents were submitted."
    return None


def plan(ev: CaseEvidence, *, values_reviewed: bool) -> list[PlanStep]:
    steps = []
    for agent in PIPELINE:
        missing = _missing(agent, ev)
        if agent is not AgentType.DOCUMENT and not values_reviewed:
            decision = Decision.WAITING_FOR_REVIEW
            reason = "Waiting for a person to check the extracted values."
        elif missing:
            decision, reason = Decision.INSUFFICIENT_EVIDENCE, missing
        else:
            decision, reason = Decision.RUN, "Relevant evidence is available."
        steps.append(PlanStep(agent, decision, reason))
    return steps


def _blocked(agent: AgentType, results: Mapping[AgentType, AgentResult]) -> str | None:
    """Why the agent cannot run because of earlier results (None: it can)."""
    if agent is AgentType.DISCREPANCY:
        # "No evidence" is itself something to report, so only errors or absence block it.
        usable = (AgentStatus.COMPLETED, AgentStatus.INSUFFICIENT_EVIDENCE)
        if not any(results[a].status in usable for a in CHECK_AGENTS if a in results):
            return "None of the checks has a result."
    if agent in (AgentType.REVIEW_PRIORITY, AgentType.REPORT):
        r = results.get(AgentType.DISCREPANCY)
        if r is None or r.status is not AgentStatus.COMPLETED:
            return f"The {AGENT_NAMES[AgentType.DISCREPANCY]} has no result."
    return None


def _submitted(ev: CaseEvidence) -> tuple[str, ...]:
    out = [e.employer_name for e in ev.employments]
    for q in ev.educations:
        out += [q.degree, q.institution, q.university or ""]
    return tuple(v for v in out if v)


def _execute(agent: Agent, ctx: AgentContext) -> AgentResult:
    try:
        return check_result(agent.run(ctx), _submitted(ctx.evidence))
    except Exception as exc:
        # Class name only: an exception message may quote candidate data.
        logger.error(
            "agent_failed", extra={"agent": agent.type.value, "error": type(exc).__name__}
        )
        return AgentResult(
            AgentStatus.ERROR,
            "This agent could not finish. It can be retried.",
            error=type(exc).__name__,
        )


def execute(
    registry: Registry,
    case_id: uuid.UUID,
    ev: CaseEvidence,
    *,
    values_reviewed: bool,
    only: frozenset[AgentType] | None = None,
    earlier: Mapping[AgentType, AgentResult] | None = None,
    readings: tuple[DocumentReading, ...] = (),
) -> list[Execution]:
    """Run the planned agents (or ``only`` some of them, on top of ``earlier`` results)."""
    results: dict[AgentType, AgentResult] = dict(earlier or {})
    out: list[Execution] = []
    for step in plan(ev, values_reviewed=values_reviewed):
        agent = registry.get(step.agent)
        if agent is None or (only is not None and step.agent not in only):
            continue
        if step.decision is Decision.WAITING_FOR_REVIEW:
            continue
        started = datetime.now(UTC)
        blocked = _blocked(step.agent, results)
        if step.decision is Decision.INSUFFICIENT_EVIDENCE:
            result = AgentResult(AgentStatus.INSUFFICIENT_EVIDENCE, step.reason)
        elif blocked:
            result = AgentResult(AgentStatus.SKIPPED, blocked)
        else:
            result = _execute(agent, AgentContext(case_id, ev, dict(results), readings))
        results[step.agent] = result
        out.append(
            Execution(
                step.agent, result, agent.version, result.model or agent.model, started,
                datetime.now(UTC),
            )
        )
    return out
