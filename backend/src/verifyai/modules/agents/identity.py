"""Identity Agent: does the candidate's name and date of birth read the same everywhere?

It compares text only. A difference is something for a person to look at; it never shows that
someone is, or is not, who they say they are.
"""

from __future__ import annotations

from verifyai.modules.agents.base import Agent, AgentContext, AgentResult
from verifyai.modules.agents.checks import CheckStatus, counts, section_checks
from verifyai.modules.agents.domain import AgentStatus, AgentType
from verifyai.modules.discrepancies.rules import evaluate

CHECKS = {"fullName": "NAME", "dateOfBirth": "DATE_OF_BIRTH", "uan": "UAN_LAST_DIGITS"}
NOTE = (
    "Differences often have ordinary reasons, such as an initial or a spelling. "
    "A person must review them."
)


class IdentityConsistencyAgent(Agent):
    type = AgentType.IDENTITY
    version = "identity-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        result = evaluate(ctx.evidence)
        section = next((s for s in result.sections if s.key == "identity"), None)
        checks = section_checks(ctx.evidence, result, section, CHECKS) if section else []
        n = counts(checks)
        if n[CheckStatus.DISCREPANCY] or n[CheckStatus.VARIATION_DETECTED]:
            summary = "Submitted identity information contains differences to review."
        elif n[CheckStatus.INSUFFICIENT_INFORMATION] or not checks:
            summary = "There was not enough information to compare every identity detail."
        else:
            summary = "Submitted identity information is consistent."
        return AgentResult(
            AgentStatus.COMPLETED,
            summary,
            tuple(f for c in checks for f in c.findings),
            {
                "checks": [c.as_output() for c in checks],
                "counts": n,
                # The address is not read from documents, so it cannot be compared.
                "not_compared": ["ADDRESS"],
                "note": NOTE,
                "ruleset_version": result.ruleset_version,
            },
        )
