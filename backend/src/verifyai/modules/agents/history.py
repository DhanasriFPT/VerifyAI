"""The audit view of the AI agents: every run, and what people decided about each finding.

It reads the write-once records themselves (runs, findings, evidence, human decisions), so nothing
is copied and nothing can drift. ``agent_links`` adds the agent side to the audit events of human
decisions; it returns ids and codes only.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.modules.agents.domain import AGENT_NAMES, AgentStatus, AgentType
from verifyai.modules.agents.models import AgentEvidence, AgentFindingRecord, AgentRun
from verifyai.modules.discrepancies.review_domain import (
    RESOLUTION_LABELS,
    FindingDecision,
    ResolutionType,
    finding_decision,
)
from verifyai.modules.discrepancies.review_models import (
    DiscrepancyResolution,
    DiscrepancyReviewNote,
)
from verifyai.modules.identity.models import User

MAX_RUNS = 200


class EvidenceReference(BaseModel):
    document_id: str | None
    field_id: str | None


class RunRecord(BaseModel):
    id: uuid.UUID
    analysis_no: int
    agent: AgentType
    name: str
    operation: str  # RUN, RETRY or AUTO
    provisional: bool
    status: AgentStatus
    output: str  # the agent's summary
    findings: dict[str, int]
    agent_version: str
    model: str | None
    error: str | None
    requested_by: str | None
    started_at: datetime
    completed_at: datetime
    input_digest: str
    evidence: list[EvidenceReference]


class HumanRecord(BaseModel):
    finding_id: uuid.UUID
    analysis_no: int
    agent: AgentType
    check: str
    label: str
    action: str  # DECISION, COMMENT or ESCALATION
    decision: FindingDecision | None
    decision_label: str | None
    override: bool  # the person did not follow the agent's finding
    reviewer: str | None
    reason: str
    recorded_at: datetime


class AgentHistory(BaseModel):
    runs: list[RunRecord]
    human: list[HumanRecord]


def agent_links(db: Session, discrepancy_ids: Iterable[uuid.UUID]) -> dict[str, Any]:
    """The agents' newest findings about these discrepancies ({} when no agent reported them)."""
    rows = db.execute(
        select(AgentFindingRecord, AgentRun)
        .join(AgentRun, AgentRun.id == AgentFindingRecord.run_id)
        .where(AgentFindingRecord.discrepancy_id.in_(list(discrepancy_ids)))
        .order_by(AgentRun.analysis_no)
    ).all()
    newest: dict[tuple[uuid.UUID | None, str], tuple[AgentFindingRecord, AgentRun]] = {
        (f.discrepancy_id, r.agent_type): (f, r) for f, r in rows
    }
    if not newest:
        return {}
    return {
        "agent_findings": sorted(str(f.id) for f, _ in newest.values()),
        "agents": sorted({r.agent_type for _, r in newest.values()}),
        "agent_labels": sorted({f.label for f, _ in newest.values()}),
    }


def decision_links(
    db: Session, discrepancy_id: uuid.UUID, decision: FindingDecision
) -> dict[str, Any]:
    links = agent_links(db, [discrepancy_id])
    return {**links, "agent_override": decision is FindingDecision.CLEARED} if links else {}


def history(db: Session, case_id: uuid.UUID) -> AgentHistory:
    runs = list(
        db.execute(
            select(AgentRun)
            .where(AgentRun.case_id == case_id)
            .order_by(AgentRun.analysis_no.desc(), AgentRun.started_at, AgentRun.id)
            .limit(MAX_RUNS)
        ).scalars()
    )
    by_run = {r.id: r for r in runs}
    findings = list(
        db.execute(
            select(AgentFindingRecord)
            .where(AgentFindingRecord.run_id.in_(list(by_run)))
            .order_by(AgentFindingRecord.position)
        ).scalars()
    )
    run_of = {f.id: f.run_id for f in findings}
    evidence: dict[uuid.UUID, set[tuple[str | None, str | None]]] = {r.id: set() for r in runs}
    for finding_id, reference in db.execute(
        select(AgentEvidence.finding_id, AgentEvidence.reference).where(
            AgentEvidence.finding_id.in_(list(run_of))
        )
    ):
        if reference.get("document_id"):
            evidence[run_of[finding_id]].add((reference["document_id"], reference.get("field_id")))
    # Decisions are shown once, against the combined list (the newest analysis that reported it).
    combined: dict[uuid.UUID, tuple[AgentFindingRecord, AgentRun]] = {}
    for f in findings:
        run = by_run[f.run_id]
        if run.agent_type != AgentType.DISCREPANCY.value or f.discrepancy_id is None:
            continue
        known = combined.get(f.discrepancy_id)
        if known is None or known[1].analysis_no < run.analysis_no:
            combined[f.discrepancy_id] = (f, run)
    ids = list(combined)
    decisions = list(
        db.execute(
            select(DiscrepancyResolution).where(DiscrepancyResolution.discrepancy_id.in_(ids))
        ).scalars()
    )
    notes = list(
        db.execute(
            select(DiscrepancyReviewNote).where(DiscrepancyReviewNote.discrepancy_id.in_(ids))
        ).scalars()
    )
    people = (
        {r.triggered_by for r in runs if r.triggered_by}
        | {d.resolved_by for d in decisions}
        | {n.created_by for n in notes}
    )
    names: dict[uuid.UUID, str] = {}
    for user_id, name in db.execute(select(User.id, User.full_name).where(User.id.in_(people))):
        names[user_id] = name

    def human(discrepancy_id: uuid.UUID, **kw: Any) -> HumanRecord:
        f, run = combined[discrepancy_id]
        return HumanRecord(
            finding_id=f.id, analysis_no=run.analysis_no, agent=AgentType(run.agent_type),
            check=f.check_code, label=f.label, **kw,
        )  # fmt: skip

    records = []
    for d in decisions:
        kind = ResolutionType(d.resolution)
        decided = finding_decision(kind)
        records.append(
            human(
                d.discrepancy_id, action="DECISION", decision=decided,
                decision_label=RESOLUTION_LABELS[kind],
                override=decided is FindingDecision.CLEARED,
                reviewer=names.get(d.resolved_by), reason=d.note, recorded_at=d.created_at,
            )
        )  # fmt: skip
    for n in notes:
        records.append(
            human(
                n.discrepancy_id, action=n.kind, decision=None, decision_label=None,
                override=False, reviewer=names.get(n.created_by), reason=n.note,
                recorded_at=n.created_at,
            )
        )  # fmt: skip
    records.sort(key=lambda r: r.recorded_at, reverse=True)

    counts: dict[uuid.UUID, dict[str, int]] = {r.id: {} for r in runs}
    for f in findings:
        counts[f.run_id][f.label] = counts[f.run_id].get(f.label, 0) + 1
    return AgentHistory(
        runs=[
            RunRecord(
                id=r.id, analysis_no=r.analysis_no, agent=AgentType(r.agent_type),
                name=AGENT_NAMES[AgentType(r.agent_type)], operation=r.trigger,
                provisional=r.provisional,
                status=AgentStatus(r.status), output=r.summary, findings=counts[r.id],
                agent_version=r.agent_version, model=r.model, error=r.error,
                requested_by=names.get(r.triggered_by) if r.triggered_by else None,
                started_at=r.started_at,
                completed_at=r.completed_at, input_digest=r.input_digest,
                evidence=[
                    EvidenceReference(document_id=doc, field_id=fld)
                    for doc, fld in sorted(evidence[r.id], key=lambda x: (x[0] or "", x[1] or ""))
                ],
            )
            for r in runs
        ],
        human=records,
    )  # fmt: skip
