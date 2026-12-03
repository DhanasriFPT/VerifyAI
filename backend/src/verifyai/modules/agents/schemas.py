from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from verifyai.modules.agents.domain import AgentStatus, AgentType, FindingLabel
from verifyai.modules.agents.orchestrator import Decision
from verifyai.modules.agents.report_agent import ANALYSIS_NOTICE


class AgentEvidenceOut(BaseModel):
    source: str
    label: str
    value: str | None
    reference: dict[str, Any]


class AgentFindingOut(BaseModel):
    id: uuid.UUID
    check: str
    label: FindingLabel
    field_name: str | None
    subject_type: str | None
    subject_id: str | None
    explanation: str
    recommendation: str | None
    confidence: float | None
    discrepancy_id: uuid.UUID | None
    evidence: list[AgentEvidenceOut]


class AgentRunOut(BaseModel):
    id: uuid.UUID
    analysis_no: int
    status: AgentStatus
    summary: str
    output: dict[str, Any]
    error: str | None
    agent_version: str
    model: str | None
    started_at: datetime
    completed_at: datetime
    provisional: bool  # some values were not yet checked by a person
    outdated: bool  # the case information changed after this run
    findings: list[AgentFindingOut]


class AgentOut(BaseModel):
    agent: AgentType
    name: str
    available: bool  # built and installed
    decision: Decision
    reason: str
    can_retry: bool
    run: AgentRunOut | None


class AgentAnalysis(BaseModel):
    notice: str = ANALYSIS_NOTICE
    can_run: bool
    values_unchecked: bool = False  # values were accepted automatically
    agents: list[AgentOut]
