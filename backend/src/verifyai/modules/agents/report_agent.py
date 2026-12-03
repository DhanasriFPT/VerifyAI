"""Report Agent: the AI-assisted part of the preliminary report, from the other agents' results.

It only arranges what is already stored. The report itself is still generated, checked and
approved by an analyst in the existing report workflow.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from verifyai.modules.agents.base import Agent, AgentContext, AgentResult
from verifyai.modules.agents.domain import (
    AGENT_NAMES,
    CHECK_AGENTS,
    AgentStatus,
    AgentType,
    FindingLabel,
)
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType

REPORT_TITLE = "AI-Assisted Preliminary BGV Report"
ANALYSIS_NOTICE = (
    "AI-Assisted Preliminary Review. Not an official government or third-party BGV verification."
)
_SECTIONS = {
    AgentType.IDENTITY: "identity_consistency",
    AgentType.EDUCATION: "education_consistency",
    AgentType.EMPLOYMENT: "employment_consistency",
}
_REVIEWED_BEFORE_REPORT = (AgentType.DOCUMENT, *CHECK_AGENTS, AgentType.DISCREPANCY,
                           AgentType.REVIEW_PRIORITY)  # fmt: skip


def _label(document_type: str) -> str:
    try:
        return EVIDENCE_CATALOGUE[EvidenceType(document_type)][1]
    except ValueError:
        return "Other document"


def _subjects(ctx: AgentContext) -> dict[str, str]:
    """What each entry is called (values, so a name is never read as the agent's wording)."""
    out = {e.id: e.employer_name for e in ctx.evidence.employments}
    out.update({q.id: q.degree for q in ctx.evidence.educations})
    out.update({d.document_id: d.label for d in ctx.evidence.documents})
    return out


def _checks(output: Mapping[str, Any], subjects: Mapping[str, str]) -> list[dict[str, Any]]:
    return [
        {
            "check": c["check"],
            "status": c["status"],
            "explanation": c["explanation"],
            "values": {
                "subject": subjects.get(c["subject_id"] or ""),
                "sources": [{"source": v["source"], "value": v["value"]} for v in c["values"]],
            },
        }
        for c in output.get("checks", [])
    ]


def _entries(
    output: Mapping[str, Any], subjects: Mapping[str, str], *labels: FindingLabel
) -> list[dict[str, Any]]:
    keep = {label.value for label in labels}
    out = []
    for e in output.get("findings", []):
        if e["classification"] not in keep:
            continue
        sources = [{"source": e["source_a"], "value": e["value_a"]}]
        if e["source_b"]:
            sources.append({"source": e["source_b"], "value": e["value_b"]})
        out.append(
            {
                "finding": e["finding"],
                "classification": e["classification"],
                "explanation": e["explanation"],
                "confidence": e["confidence"],
                "values": {
                    "subject": subjects.get(e["subject_id"] or ""),
                    "sources": [*sources, *e["values"]],
                },
            }
        )
    return out


class PreliminaryReportAgent(Agent):
    type = AgentType.REPORT
    version = "report-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        results = ctx.results
        subjects = _subjects(ctx)
        discrepancy = results[AgentType.DISCREPANCY]
        L = FindingLabel  # noqa: N806
        priority = results.get(AgentType.REVIEW_PRIORITY)
        has_priority = priority is not None and priority.status is AgentStatus.COMPLETED
        documents = results.get(AgentType.DOCUMENT)
        output: dict[str, Any] = {
            "title": REPORT_TITLE,
            "notice": ANALYSIS_NOTICE,
            "documents_reviewed": [
                {
                    "document": _label(d["submitted_as"]),
                    "readable": d["readable"],
                    "warnings": len(d["warnings"]),
                }
                for d in (documents.output.get("documents", []) if documents else [])
            ],
            "checks_performed": [
                {
                    "agent": AGENT_NAMES[a],
                    "status": results[a].status.value if a in results else None,
                    "summary": results[a].summary if a in results else "Not run.",
                }
                for a in _REVIEWED_BEFORE_REPORT
            ],
        }
        for agent, key in _SECTIONS.items():
            r = results.get(agent)
            output[key] = {
                "status": r.status.value if r else None,
                "summary": r.summary if r else "Not run.",
                "checks": _checks(r.output, subjects) if r else [],
            }
        output.update(
            {
                "discrepancies": _entries(
                    discrepancy.output, subjects, L.DISCREPANCY, L.MINOR_VARIATION
                ),
                "missing_evidence": _entries(
                    discrepancy.output, subjects, L.MISSING_EVIDENCE, L.INSUFFICIENT_INFORMATION
                ),
                "review_priority": {
                    "priority": priority.output["review_priority"],
                    "reasons": priority.output["reasons"],
                    "note": priority.output["note"],
                }
                if priority is not None and has_priority
                else None,
                "ai_explanation": " ".join(
                    [
                        discrepancy.summary,
                        priority.summary
                        if priority is not None and has_priority
                        else "A review priority is not available.",
                        "These are recommendations. A person reviews every finding and decides.",
                    ]
                ),
            }
        )
        return AgentResult(
            AgentStatus.COMPLETED,
            "The AI-assisted part of the preliminary report is ready for human review.",
            (),
            output,
        )
