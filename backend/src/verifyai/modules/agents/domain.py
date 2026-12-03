"""Agent vocabulary. Agents recommend; people decide.

Nothing here replaces the three preliminary outcomes of a case: the finding labels describe one
comparison, and the review priority only orders the analyst's work (it never rates a candidate).
"""

from __future__ import annotations

from enum import StrEnum


class AgentType(StrEnum):
    DOCUMENT = "DOCUMENT"
    IDENTITY = "IDENTITY"
    EDUCATION = "EDUCATION"
    EMPLOYMENT = "EMPLOYMENT"
    DISCREPANCY = "DISCREPANCY"
    REVIEW_PRIORITY = "REVIEW_PRIORITY"
    REPORT = "REPORT"


AGENT_NAMES: dict[AgentType, str] = {
    AgentType.DOCUMENT: "Document Agent",
    AgentType.IDENTITY: "Identity Agent",
    AgentType.EDUCATION: "Education Agent",
    AgentType.EMPLOYMENT: "Employment Agent",
    AgentType.DISCREPANCY: "Discrepancy Agent",
    AgentType.REVIEW_PRIORITY: "Review Priority Agent",
    AgentType.REPORT: "Report Agent",
}

# Execution order. Agents run one after another, so a later agent sees the earlier results.
PIPELINE: tuple[AgentType, ...] = tuple(AgentType)
CHECK_AGENTS = (AgentType.IDENTITY, AgentType.EDUCATION, AgentType.EMPLOYMENT)

# Agents whose results each agent uses. On a retry, everything downstream runs again.
DEPENDS_ON: dict[AgentType, tuple[AgentType, ...]] = {
    AgentType.DOCUMENT: (),
    AgentType.IDENTITY: (),
    AgentType.EDUCATION: (),
    AgentType.EMPLOYMENT: (),
    AgentType.DISCREPANCY: CHECK_AGENTS,
    AgentType.REVIEW_PRIORITY: (AgentType.DISCREPANCY,),
    AgentType.REPORT: (AgentType.DISCREPANCY, AgentType.REVIEW_PRIORITY),
}


class AgentStatus(StrEnum):
    COMPLETED = "COMPLETED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"  # nothing relevant to look at
    SKIPPED = "SKIPPED"  # an agent it needs has no result
    ERROR = "ERROR"  # this agent could not finish; it can be retried


class FindingLabel(StrEnum):
    MATCH = "MATCH"
    MINOR_VARIATION = "MINOR_VARIATION"
    DISCREPANCY = "DISCREPANCY"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"


# A comparison is only reported between two named sources.
TWO_SOURCE_LABELS = frozenset(
    {FindingLabel.MATCH, FindingLabel.MINOR_VARIATION, FindingLabel.DISCREPANCY}
)


class RunTrigger(StrEnum):
    RUN = "RUN"
    RETRY = "RETRY"
    AUTO = "AUTO"  # started by the system, not by a person


def downstream(agent: AgentType) -> frozenset[AgentType]:
    """``agent`` and every agent that (directly or not) uses its result."""
    out = {agent}
    for a in PIPELINE:
        if out.intersection(DEPENDS_ON[a]):
            out.add(a)
    return frozenset(out)
