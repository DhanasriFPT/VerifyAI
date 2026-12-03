"""Review Priority Agent (the specification's RiskAssessmentAgent).

It orders the analyst's work by what was found in the submitted evidence, and says why. It is not
a rating of the candidate and it never suggests an employment decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from verifyai.modules.agents.base import Agent, AgentContext, AgentFinding, AgentResult
from verifyai.modules.agents.domain import AGENT_NAMES, AgentStatus, AgentType, FindingLabel
from verifyai.modules.discrepancies.rules import LOW_CONFIDENCE_THRESHOLD, EvidenceSource


class Priority(StrEnum):
    LOW = "LOW_REVIEW_PRIORITY"
    MEDIUM = "MEDIUM_REVIEW_PRIORITY"
    HIGH = "HIGH_REVIEW_PRIORITY"


_LEVEL = {Priority.LOW: 0, Priority.MEDIUM: 1, Priority.HIGH: 2}
# Differences that often have an ordinary reason (a title, a branch name, a second job).
SMALL_DIFFERENCES = frozenset({"DESIGNATION", "SPECIALIZATION", "EMPLOYMENT_OVERLAP"})
HIGH_AT = 2  # this many important differences make the case a high review priority

NOTE = (
    "The priority only orders the analyst's work. It does not rate the candidate and is not a "
    "recommendation about employment."
)


@dataclass(frozen=True)
class Item:
    finding: AgentFinding
    priority: Priority
    important: bool  # an important difference between two sources
    reason: str


def _documents(f: AgentFinding) -> int:
    return len({e.document_id for e in f.evidence if e.source == EvidenceSource.DOCUMENT})


def assess(f: AgentFinding) -> Item:
    low_confidence = f.confidence is not None and f.confidence < LOW_CONFIDENCE_THRESHOLD
    if f.label is FindingLabel.DISCREPANCY:
        if f.check in SMALL_DIFFERENCES:
            return Item(f, Priority.LOW, False, "This difference often has an ordinary reason.")
        return Item(f, Priority.MEDIUM, True, "Two sources state different values.")
    if f.label is FindingLabel.MINOR_VARIATION:
        if _documents(f) > 1:
            return Item(
                f, Priority.MEDIUM, False, "The same kind of variation is on several documents."
            )
        if low_confidence:
            return Item(
                f, Priority.MEDIUM, False, "The variation was read with low confidence."
            )
        return Item(f, Priority.LOW, False, "Only the way the value is written differs.")
    if f.label is FindingLabel.MISSING_EVIDENCE:
        if f.check == "REQUIRED_DOCUMENT":
            return Item(f, Priority.MEDIUM, False, "A required document is missing.")
        return Item(f, Priority.LOW, False, "There is no document for this entry.")
    if f.check == "DOCUMENT_READABILITY":
        return Item(f, Priority.MEDIUM, False, "A submitted document could not be fully read.")
    return Item(f, Priority.LOW, False, "There is not enough information to compare this.")


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class RiskAssessmentAgent(Agent):
    type = AgentType.REVIEW_PRIORITY
    version = "review-priority-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        discrepancy = ctx.results[AgentType.DISCREPANCY]
        not_covered = [AgentType(a) for a in discrepancy.output.get("not_covered", [])]
        items = [assess(f) for f in discrepancy.findings]
        important = sum(i.important for i in items)
        priority = max((i.priority for i in items), key=_LEVEL.__getitem__, default=Priority.LOW)
        reasons: list[str] = []
        if important >= HIGH_AT:
            priority = Priority.HIGH
            reasons.append(
                f"{important} important differences were found between submitted sources."
            )
        elif important:
            reasons.append("1 important difference was found between submitted sources.")
        small = sum(i.finding.label is FindingLabel.DISCREPANCY for i in items) - important
        if small:
            reasons.append(_count(small, "smaller difference was", "smaller differences were")
                           + " found.")  # fmt: skip
        if n := sum(i.finding.label is FindingLabel.MINOR_VARIATION for i in items):
            reasons.append(_count(n, "value is", "values are") + " written differently.")
        if n := sum(i.finding.label is FindingLabel.MISSING_EVIDENCE for i in items):
            reasons.append(_count(n, "document is", "documents are") + " missing.")
        if n := sum(i.finding.label is FindingLabel.INSUFFICIENT_INFORMATION for i in items):
            reasons.append(_count(n, "item has", "items have") + " not enough information.")
        if not_covered:
            names = ", ".join(AGENT_NAMES[a] for a in not_covered)
            reasons.append(f"A person must check what was not covered: {names}.")
            if priority is Priority.LOW:
                priority = Priority.MEDIUM
        if not reasons:
            reasons.append("No differences or missing documents were found.")
        order = sorted(items, key=lambda i: -_LEVEL[i.priority])
        return AgentResult(
            AgentStatus.COMPLETED,
            f"{priority.value.split('_')[0].capitalize()} review priority. " + " ".join(reasons),
            (),  # the findings belong to the Discrepancy Agent; this only orders them
            {
                "review_priority": priority.value,
                "reasons": reasons,
                "items": [
                    {
                        "finding": i.finding.check,
                        "classification": i.finding.label.value,
                        "subject_type": i.finding.subject_type,
                        "subject_id": i.finding.subject_id,
                        "priority": i.priority.value,
                        "reason": i.reason,
                    }
                    for i in order
                ],
                "note": NOTE,
            },
        )
