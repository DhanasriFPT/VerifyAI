"""Employment Agent: does the employment history the candidate entered agree with the documents?

A document consistency check. No employer is contacted.
"""

from __future__ import annotations

from verifyai.modules.agents.base import Agent, AgentContext, AgentFinding, AgentResult
from verifyai.modules.agents.checks import (
    Check,
    CheckStatus,
    counts,
    entry_checks,
    from_rule,
)
from verifyai.modules.agents.domain import AgentStatus, AgentType, FindingLabel
from verifyai.modules.discrepancies.normalization import PartialDate
from verifyai.modules.discrepancies.rules import (
    CellMatch,
    EngineResult,
    EvidenceRef,
    EvidenceSource,
    Finding,
    Section,
    evaluate,
)

CHECKS = {
    "employer": "EMPLOYER",
    "employeeId": "EMPLOYEE_ID",
    "designation": "DESIGNATION",
    "startDate": "START_DATE",
    "endDate": "END_DATE",
    "payPeriod": "PAY_PERIOD",
}
# Rules about a whole employment rather than one compared value.
RULE_CHECKS = {
    "TIMELINE.GAP.v1": "EMPLOYMENT_GAP",
    "TIMELINE.OVERLAP.v1": "EMPLOYMENT_OVERLAP",
    "DOCS.PER_EMPLOYER.v1": "SUPPORTING_DOCUMENT",
}
_STATUS = {
    FindingLabel.DISCREPANCY: CheckStatus.DISCREPANCY,
    FindingLabel.MISSING_EVIDENCE: CheckStatus.MISSING_EVIDENCE,
    FindingLabel.INSUFFICIENT_INFORMATION: CheckStatus.INSUFFICIENT_INFORMATION,
}
MISSING = "No employment document was provided for this employment."
NOTE = "These checks compare submitted information only. The employer has not been contacted."


def _rule_check(f: Finding) -> Check:
    finding = from_rule(f, RULE_CHECKS[f.rule_id])
    return Check(
        finding.check, f.subject_type.value, f.subject_id, _STATUS[finding.label], f.evidence,
        (finding,),
    )  # fmt: skip


def _length(months: int) -> str:
    years, rest = divmod(months, 12)
    parts = [
        f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((years, "year"), (rest, "month")) if n
    ]
    return " ".join(parts) or "less than 1 month"


def _months(start: str | None, end: str | None) -> int | None:
    a, b = PartialDate.parse(start), PartialDate.parse(end)
    if a is None or b is None:
        return None
    total = (b.year - a.year) * 12 + b.month - a.month
    return total if total >= 0 else None


def _duration(section: Section) -> Check | None:
    """Length of the employment, in months, from each source that states both dates.

    Shown only: when it differs, the start or end date finding already reports why."""
    rows = {r.key: {c.column: c for c in r.cells} for r in section.rows}
    start, end = rows.get("startDate", {}), rows.get("endDate", {})
    values: list[EvidenceRef] = []
    lengths: list[int] = []
    for column in section.columns:
        a, b = start.get(column.key), end.get(column.key)
        if a is None or b is None or CellMatch.MISSING in (a.match, b.match):
            continue
        months = _months(a.value, b.value)
        if months is None:
            continue  # a current job has no end date, so it has no length yet
        lengths.append(months)
        known = [c.confidence for c in (a, b) if c.confidence is not None]
        values.append(
            EvidenceRef(
                source=column.source, label=column.label, value=_length(months),
                entity_type=section.subject_type.value, entity_id=section.subject_id,
                document_id=column.document_id, document_type=column.document_type,
                confidence=min(known) if known else None,
            )
        )  # fmt: skip
    if len(values) < 2 or values[0].source != EvidenceSource.CANDIDATE_DECLARED:
        return None
    same = len(set(lengths)) == 1
    finding = AgentFinding(
        check="EMPLOYMENT_DURATION",
        label=FindingLabel.MATCH if same else FindingLabel.DISCREPANCY,
        explanation="The employment length is the same in every source."
        if same
        else "The employment length differs between sources: "
        + "; ".join(f"{v.label} {v.value}" for v in values)
        + ".",
        evidence=tuple(values),
    )
    return Check(
        finding.check, section.subject_type.value, section.subject_id,
        CheckStatus.MATCH if same else CheckStatus.DISCREPANCY, tuple(values), (finding,),
    )  # fmt: skip


def _unplaced(result: EngineResult) -> list[AgentFinding]:
    """Documents that do not belong to any employment the candidate entered."""
    return [
        from_rule(f, "DOCUMENT_ASSOCIATION")
        for f in result.findings
        if f.rule_id == "EMP.ASSOCIATION.v1"
    ]


class EmploymentVerificationAgent(Agent):
    type = AgentType.EMPLOYMENT
    version = "employment-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        result = evaluate(ctx.evidence)
        rules = [_rule_check(f) for f in result.findings if f.rule_id in RULE_CHECKS]
        # A required letter that is missing already says what is missing for that employment.
        reported = {c.subject_id for c in rules if c.check == "SUPPORTING_DOCUMENT"}
        checks: list[Check] = []
        durations: list[Check] = []
        for s in result.sections:
            if not s.key.startswith("employment:"):
                continue
            for c in entry_checks(ctx.evidence, result, s, CHECKS, MISSING):
                if c.check == "SUPPORTING_DOCUMENT" and c.subject_id in reported:
                    continue
                checks.append(c)
            if (d := _duration(s)) is not None:
                durations.append(d)
        checks += rules
        unplaced = _unplaced(result)
        every = [*checks, *durations]
        n = counts(every)
        if n[CheckStatus.DISCREPANCY] or unplaced:
            summary = "Submitted employment evidence contains discrepancies."
        elif n[CheckStatus.MISSING_EVIDENCE] or n[CheckStatus.INSUFFICIENT_INFORMATION]:
            summary = (
                "Some employment details need an explanation or could not be compared with a "
                "document."
            )
        else:
            summary = "Employment evidence is consistent."
        return AgentResult(
            AgentStatus.COMPLETED,
            summary,
            (*(f for c in checks for f in c.findings), *unplaced),
            {
                "checks": [c.as_output() for c in every],
                "counts": n,
                "unplaced_documents": [f.subject_id for f in unplaced],
                "note": NOTE,
                "ruleset_version": result.ruleset_version,
            },
        )
