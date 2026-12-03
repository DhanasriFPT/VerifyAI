"""Discrepancy Agent: one list of everything the other agents found, each with its evidence.

It decides nothing new: every entry comes from an agent's finding or from a comparison rule about
the submitted documents as a whole (a required document that is missing, an unreadable file).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from verifyai.modules.agents.base import Agent, AgentContext, AgentFinding, AgentResult
from verifyai.modules.agents.checks import from_rule, missing_documents
from verifyai.modules.agents.domain import (
    AGENT_NAMES,
    CHECK_AGENTS,
    AgentStatus,
    AgentType,
    FindingLabel,
)
from verifyai.modules.agents.education import MISSING as NO_EDUCATION_DOCUMENT
from verifyai.modules.agents.employment import MISSING as NO_EMPLOYMENT_DOCUMENT
from verifyai.modules.agents.employment import RULE_CHECKS
from verifyai.modules.cases.domain import EvidenceType
from verifyai.modules.discrepancies.rules import (
    CaseEvidence,
    DiscrepancyCode,
    EvidenceRef,
    EvidenceSource,
    Finding,
    evaluate,
)

_CHECKS = {
    **RULE_CHECKS,
    "DOCS.REQUIRED.v1": "REQUIRED_DOCUMENT",
    "DOCS.READING.v1": "DOCUMENT_READABILITY",
    "DOCS.TYPE.v1": "DOCUMENT_TYPE",
    "EDU.ASSOCIATION.v1": "DOCUMENT_ASSOCIATION",
    "EMP.ASSOCIATION.v1": "DOCUMENT_ASSOCIATION",
}
_OWNER_BY_RULE = {
    "EDU.ASSOCIATION.v1": AgentType.EDUCATION,
    "EMP.ASSOCIATION.v1": AgentType.EMPLOYMENT,
}
_OWNER_BY_SUBJECT = {
    "PROFILE": AgentType.IDENTITY,
    "EDUCATION": AgentType.EDUCATION,
    "EMPLOYMENT": AgentType.EMPLOYMENT,
}
_AREA_DOCUMENTS = {
    "EDUCATION": {EvidenceType.DEGREE_CERTIFICATE.value, EvidenceType.MARKSHEET.value},
    "EMPLOYMENT": {
        EvidenceType.EXPERIENCE_LETTER.value,
        EvidenceType.RELIEVING_LETTER.value,
        EvidenceType.OFFER_LETTER.value,
        EvidenceType.PAYSLIP.value,
    },
}
# Most important first.
_ORDER = (
    FindingLabel.DISCREPANCY,
    FindingLabel.MISSING_EVIDENCE,
    FindingLabel.INSUFFICIENT_INFORMATION,
    FindingLabel.MINOR_VARIATION,
)

Key = tuple[str | None, str | None, str | None, str]


def _key(f: AgentFinding) -> Key:
    return f.subject_type, f.subject_id, f.field_name, f.explanation


def _owner(f: Finding) -> AgentType | None:
    return _OWNER_BY_RULE.get(f.rule_id) or _OWNER_BY_SUBJECT.get(f.subject_type.value)


def _from_rule(ev: CaseEvidence, f: Finding) -> AgentFinding:
    check = _CHECKS.get(f.rule_id, f.code.value)
    if f.rule_id != "DOCS.TYPE.v1":
        return from_rule(f, check)
    # Name both sides: what the candidate submitted it as, and what its content reads like.
    doc = next(d for d in ev.documents if d.document_id == f.subject_id)
    detected = (doc.classified_type or "").replace("_", " ").capitalize()
    evidence = (
        EvidenceRef(
            source=EvidenceSource.CANDIDATE_DECLARED, label="Submitted as", value=doc.label,
            document_id=doc.document_id,
        ),
        replace(f.evidence[0], value=detected),
    )  # fmt: skip
    return from_rule(replace(f, evidence=evidence), check)


def _generic_missing(f: AgentFinding) -> bool:
    return f.explanation in (NO_EDUCATION_DOCUMENT, NO_EMPLOYMENT_DOCUMENT)


def collect(ctx: AgentContext) -> tuple[list[AgentFinding], list[AgentType]]:
    """(all findings, agents whose area is not covered because they have no result)."""
    ev = ctx.evidence
    rules = evaluate(ev)
    uncovered = [
        a
        for a in CHECK_AGENTS
        if a not in ctx.results or ctx.results[a].status is AgentStatus.ERROR
    ]
    found = [
        f for a in CHECK_AGENTS if a in ctx.results and a not in uncovered
        for f in ctx.results[a].findings
    ]  # fmt: skip
    # An agent without documents to read was not run: name what is missing for each entry.
    for a, text in (
        (AgentType.EDUCATION, NO_EDUCATION_DOCUMENT),
        (AgentType.EMPLOYMENT, NO_EMPLOYMENT_DOCUMENT),
    ):
        result = ctx.results.get(a)
        if result is not None and result.status is AgentStatus.INSUFFICIENT_EVIDENCE:
            found += missing_documents(rules, a.value.lower(), text)
    seen = {_key(f) for f in found}
    for rule in rules.findings:
        if _owner(rule) in uncovered:
            continue
        f = _from_rule(ev, rule)
        if _key(f) not in seen:
            seen.add(_key(f))
            found.append(f)
    # With a single entry, "no degree certificate" already says that its document is missing.
    required = {
        f.field_name for f in rules.findings if f.code is DiscrepancyCode.MISSING_DOCUMENT
    }
    entries = {"EDUCATION": len(ev.educations), "EMPLOYMENT": len(ev.employments)}
    for area, types in _AREA_DOCUMENTS.items():
        if entries[area] == 1 and required & types:
            found = [f for f in found if not (_generic_missing(f) and f.subject_type == area)]
    return found, uncovered


def _entry(f: AgentFinding) -> dict[str, Any]:
    a = f.evidence[0]
    b = f.evidence[1] if len(f.evidence) > 1 else None
    return {
        "finding": f.check,
        "classification": f.label.value,
        "subject_type": f.subject_type,
        "subject_id": f.subject_id,
        "source_a": a.label,
        "value_a": a.value,
        "source_b": b.label if b else None,
        "value_b": b.value if b else None,
        "values": [{"source": e.label, "value": e.value} for e in f.evidence[2:]],
        "explanation": f.explanation,
        "confidence": f.confidence,
    }


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class DiscrepancyAnalysisAgent(Agent):
    type = AgentType.DISCREPANCY
    version = "discrepancy-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        found, uncovered = collect(ctx)
        counts = {label.value: sum(f.label is label for f in found) for label in FindingLabel}
        open_findings = sorted(
            (f for f in found if f.label is not FindingLabel.MATCH),
            key=lambda f: _ORDER.index(f.label),
        )
        parts = [
            _plural(counts[FindingLabel.DISCREPANCY], "discrepancy", "discrepancies"),
            _plural(counts[FindingLabel.MINOR_VARIATION], "minor variation", "minor variations"),
            _plural(counts[FindingLabel.MISSING_EVIDENCE], "missing document",
                    "missing documents"),
            _plural(counts[FindingLabel.INSUFFICIENT_INFORMATION],
                    "item with not enough information", "items with not enough information"),
        ]  # fmt: skip
        summary = ", ".join(parts) + "."
        if uncovered:
            names = ", ".join(AGENT_NAMES[a] for a in uncovered)
            summary += f" Not covered, because there is no result: {names}."
        return AgentResult(
            AgentStatus.COMPLETED,
            summary,
            tuple(open_findings),
            {
                "findings": [_entry(f) for f in open_findings],
                "counts": counts,
                "not_covered": [a.value for a in uncovered],
            },
        )
