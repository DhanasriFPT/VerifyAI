"""The agents this installation can run. Each agent is added here when it is built."""

from __future__ import annotations

from verifyai.modules.agents.base import Agent
from verifyai.modules.agents.discrepancy import DiscrepancyAnalysisAgent
from verifyai.modules.agents.document import DocumentAgent
from verifyai.modules.agents.domain import AgentType
from verifyai.modules.agents.education import EducationVerificationAgent
from verifyai.modules.agents.employment import EmploymentVerificationAgent
from verifyai.modules.agents.identity import IdentityConsistencyAgent
from verifyai.modules.agents.priority import RiskAssessmentAgent
from verifyai.modules.agents.report_agent import PreliminaryReportAgent


def build_registry() -> dict[AgentType, Agent]:
    agents: list[Agent] = [
        DocumentAgent(),
        IdentityConsistencyAgent(),
        EducationVerificationAgent(),
        EmploymentVerificationAgent(),
        DiscrepancyAnalysisAgent(),
        RiskAssessmentAgent(),
        PreliminaryReportAgent(),
    ]
    return {a.type: a for a in agents}
