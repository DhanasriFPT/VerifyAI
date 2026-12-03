"""Education Agent: do the education details the candidate entered agree with the documents?

A document consistency check. It does not contact, and says nothing on behalf of, a university.
"""

from __future__ import annotations

from dataclasses import replace

from verifyai.modules.agents.base import Agent, AgentContext, AgentFinding, AgentResult
from verifyai.modules.agents.checks import (
    Check,
    CheckStatus,
    counts,
    entry_checks,
    from_rule,
    section_checks,
)
from verifyai.modules.agents.domain import AgentStatus, AgentType
from verifyai.modules.discrepancies.rules import (
    EDUCATION_DOC_TYPES,
    CaseEvidence,
    EngineResult,
    evaluate,
)

CHECKS = {
    "institution": "COLLEGE",
    "university": "UNIVERSITY",
    "degree": "DEGREE",
    "specialization": "SPECIALIZATION",
    "graduationYear": "GRADUATION_YEAR",
}
MISSING = "No degree certificate or marksheet was provided for this qualification."
NOTE = (
    "These checks compare submitted information only. The university or college has not been "
    "contacted."
)


def _name_check(ev: CaseEvidence) -> list[Check]:
    """The candidate's name on the education documents alone."""
    documents = tuple(d for d in ev.documents if d.document_type in EDUCATION_DOC_TYPES)
    only = replace(ev, documents=documents)
    result = evaluate(only)
    section = next((s for s in result.sections if s.key == "identity"), None)
    return section_checks(only, result, section, {"fullName": "CANDIDATE_NAME"}) if section else []


def _unplaced(result: EngineResult) -> list[AgentFinding]:
    """Documents that do not belong to any qualification the candidate entered."""
    return [
        from_rule(f, "DOCUMENT_ASSOCIATION")
        for f in result.findings
        if f.rule_id == "EDU.ASSOCIATION.v1"
    ]


class EducationVerificationAgent(Agent):
    type = AgentType.EDUCATION
    version = "education-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        result = evaluate(ctx.evidence)
        checks = [
            c
            for s in result.sections
            if s.key.startswith("education:")
            for c in entry_checks(ctx.evidence, result, s, CHECKS, MISSING)
        ]
        names = _name_check(ctx.evidence)
        unplaced = _unplaced(result)
        every = [*names, *checks]
        n = counts(every)
        if n[CheckStatus.DISCREPANCY] or n[CheckStatus.VARIATION_DETECTED] or unplaced:
            summary = "Submitted education evidence contains discrepancies."
        elif n[CheckStatus.MISSING_EVIDENCE] or n[CheckStatus.INSUFFICIENT_INFORMATION]:
            summary = "Some education details could not be compared with a document."
        else:
            summary = "Education evidence is consistent."
        return AgentResult(
            AgentStatus.COMPLETED,
            summary,
            # A name difference is the Identity Agent's finding; it is only shown here.
            (*(f for c in checks for f in c.findings), *unplaced),
            {
                "checks": [c.as_output() for c in every],
                "counts": n,
                "unplaced_documents": [f.subject_id for f in unplaced],
                "note": NOTE,
                "ruleset_version": result.ruleset_version,
            },
        )
