"""Turns the results of the existing comparison rules into agent checks and findings.

The rules stay the only place where values are compared, so an agent can never disagree with
the Evidence Matrix or the Findings tab.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from verifyai.modules.agents.base import AgentFinding
from verifyai.modules.agents.domain import FindingLabel
from verifyai.modules.discrepancies.enrichment import POLICY
from verifyai.modules.discrepancies.rules import (
    SUPPLEMENTARY_DOC_TYPES,
    CaseEvidence,
    Cell,
    CellMatch,
    DiscrepancyCode,
    EngineResult,
    EvidenceRef,
    EvidenceSource,
    Finding,
    Row,
    Section,
)

_LABELS: dict[DiscrepancyCode, FindingLabel] = {
    DiscrepancyCode.NAME_VARIATION: FindingLabel.MINOR_VARIATION,
    DiscrepancyCode.MISSING_DOCUMENT: FindingLabel.MISSING_EVIDENCE,
    # A gap is not a difference between sources: it may only need an explanation.
    DiscrepancyCode.EMPLOYMENT_GAP: FindingLabel.INSUFFICIENT_INFORMATION,
    DiscrepancyCode.MISSING_FIELD: FindingLabel.INSUFFICIENT_INFORMATION,
    DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE: FindingLabel.INSUFFICIENT_INFORMATION,
}


class CheckStatus(StrEnum):
    MATCH = "MATCH"
    VARIATION_DETECTED = "VARIATION_DETECTED"
    DISCREPANCY = "DISCREPANCY"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"


# Most important first: what the status of a check with several findings is.
_PRECEDENCE: tuple[tuple[FindingLabel, CheckStatus], ...] = (
    (FindingLabel.DISCREPANCY, CheckStatus.DISCREPANCY),
    (FindingLabel.MINOR_VARIATION, CheckStatus.VARIATION_DETECTED),
    (FindingLabel.MISSING_EVIDENCE, CheckStatus.MISSING_EVIDENCE),
    (FindingLabel.INSUFFICIENT_INFORMATION, CheckStatus.INSUFFICIENT_INFORMATION),
    (FindingLabel.MATCH, CheckStatus.MATCH),
)


def label_for(code: DiscrepancyCode) -> FindingLabel:
    return _LABELS.get(code, FindingLabel.DISCREPANCY)


def lowest_confidence(evidence: Iterable[EvidenceRef]) -> float | None:
    known = [e.confidence for e in evidence if e.confidence is not None]
    return min(known) if known else None


def from_rule(f: Finding, check: str) -> AgentFinding:
    label = label_for(f.code)
    if label is FindingLabel.DISCREPANCY and len(f.evidence) < 2:
        label = FindingLabel.INSUFFICIENT_INFORMATION  # nothing to set it against
    return AgentFinding(
        check=check,
        label=label,
        explanation=f.explanation,
        evidence=f.evidence,
        field_name=f.field_name,
        subject_type=f.subject_type.value,
        subject_id=f.subject_id,
        recommendation=POLICY[f.code][1],
        confidence=lowest_confidence(f.evidence),
    )


def _cell_ref(ev: CaseEvidence, section: Section, row: Row, cell: Cell) -> EvidenceRef:
    column = next(c for c in section.columns if c.key == cell.column)
    if column.source == EvidenceSource.CANDIDATE_DECLARED:
        return EvidenceRef(
            source=column.source, label=column.label, value=cell.value, field_name=row.key,
            entity_type=section.subject_type.value, entity_id=section.subject_id,
        )  # fmt: skip
    doc = next(d for d in ev.documents if d.document_id == cell.document_id)
    source = next((f for f in doc.fields.values() if f.field_id == cell.field_id), None)
    return EvidenceRef(
        source=column.source, label=column.label, value=cell.value,
        field_name=source.name if source else row.key, document_id=doc.document_id,
        document_type=doc.document_type.value, field_id=cell.field_id,
        page=source.page if source else None,
        evidence_text=source.evidence_text if source else None,
        review_status=cell.review_status, confidence=cell.confidence,
    )  # fmt: skip


@dataclass(frozen=True)
class Check:
    check: str
    subject_type: str
    subject_id: str | None
    status: CheckStatus
    values: tuple[EvidenceRef, ...]  # every value that was available, from every source
    findings: tuple[AgentFinding, ...]

    def as_output(self) -> dict[str, Any]:
        same = self.status is CheckStatus.MATCH
        # The finding that decided the status, and the document value it is about.
        main = next(
            (f for label, _ in _PRECEDENCE for f in self.findings if f.label is label), None
        )
        shown = main.evidence if main else self.values
        declared = next(
            (e.value for e in self.values if e.source == EvidenceSource.CANDIDATE_DECLARED), None
        )
        document = next((e.value for e in shown if e.source == EvidenceSource.DOCUMENT), None)
        return {
            "candidate_value": declared,
            "evidence_value": document,
            "explanation": main.explanation if main else None,
            "check": self.check,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "status": self.status.value,
            "values": [
                {"source": e.label, "value": e.value, "document_id": e.document_id}
                for e in self.values
            ],
            "recommendation": "NO_ACTION_NEEDED" if same else "REVIEW_REQUIRED",
        }


def _row_check(ev: CaseEvidence, result: EngineResult, s: Section, row: Row, name: str) -> Check:
    rule_findings = [
        f
        for f in result.findings
        if f.subject_type == s.subject_type
        and f.subject_id == s.subject_id
        and f.field_name == row.key
    ]
    found = [from_rule(f, name) for f in rule_findings]
    values = tuple(_cell_ref(ev, s, row, c) for c in row.cells if c.value is not None)
    matched = tuple(
        _cell_ref(ev, s, row, c)
        for c in row.cells
        if c.value is not None
        and c.match in (CellMatch.BASELINE, CellMatch.EXACT, CellMatch.NORMALIZED)
    )
    differs = any(
        f.label in (FindingLabel.DISCREPANCY, FindingLabel.MINOR_VARIATION) for f in found
    )
    subject: dict[str, Any] = {
        "subject_type": s.subject_type.value,
        "subject_id": s.subject_id,
        "field_name": row.key,
    }
    if not differs and len(matched) >= 2:
        normalized = any(c.match == CellMatch.NORMALIZED for c in row.cells)
        found.append(
            AgentFinding(
                check=name,
                label=FindingLabel.MATCH,
                explanation="The values agree after allowing for format differences."
                if normalized
                else "The values agree.",
                evidence=matched,
                confidence=lowest_confidence(matched),
                **subject,
            )
        )
    elif not found and values:
        found.append(
            AgentFinding(
                check=name,
                label=FindingLabel.INSUFFICIENT_INFORMATION,
                explanation="There was no second value to compare with.",
                evidence=values,
                confidence=lowest_confidence(values),
                **subject,
            )
        )
    labels = {f.label for f in found}
    status = next(
        (st for label, st in _PRECEDENCE if label in labels), CheckStatus.INSUFFICIENT_INFORMATION
    )
    return Check(name, s.subject_type.value, s.subject_id, status, values, tuple(found))


def _supporting_document(section: Section, missing: str) -> Check | None:
    """A check that says no supporting document was given for an entry (a resume alone is the
    candidate's own statement)."""
    supplementary = {t.value for t in SUPPLEMENTARY_DOC_TYPES}
    if any(c.document_type and c.document_type not in supplementary for c in section.columns):
        return None
    ref = EvidenceRef(
        source=EvidenceSource.CANDIDATE_DECLARED, label="Candidate declared",
        value=section.title.split(": ", 1)[-1], entity_type=section.subject_type.value,
        entity_id=section.subject_id,
    )  # fmt: skip
    finding = AgentFinding(
        check="SUPPORTING_DOCUMENT",
        label=FindingLabel.MISSING_EVIDENCE,
        explanation=missing,
        evidence=(ref,),
        subject_type=section.subject_type.value,
        subject_id=section.subject_id,
        recommendation="REQUEST_MISSING_DOCUMENT",
    )
    return Check(
        finding.check, section.subject_type.value, section.subject_id,
        CheckStatus.MISSING_EVIDENCE, (ref,), (finding,),
    )  # fmt: skip


def missing_documents(result: EngineResult, area: str, text: str) -> list[AgentFinding]:
    """One finding per declared entry of the area without any supporting document."""
    absent = (
        _supporting_document(s, text) for s in result.sections if s.key.startswith(f"{area}:")
    )
    return [f for c in absent if c for f in c.findings]


def entry_checks(
    ev: CaseEvidence,
    result: EngineResult,
    section: Section,
    names: Mapping[str, str],
    missing: str,
) -> list[Check]:
    """Checks of one declared education or employment entry."""
    absent = _supporting_document(section, missing)
    if absent and len(section.columns) == 1:
        return [absent]  # nothing to compare with
    rows = section_checks(ev, result, section, names)
    return [absent, *rows] if absent else rows


def _optional_and_absent(c: Check) -> bool:
    """The candidate did not enter this (optional) detail and no two documents state it."""
    declared = any(e.source == EvidenceSource.CANDIDATE_DECLARED for e in c.values)
    flagged = any(
        f.label in (FindingLabel.DISCREPANCY, FindingLabel.MINOR_VARIATION) for f in c.findings
    )
    low = any("low confidence" in f.explanation for f in c.findings)
    return not declared and len(c.values) < 2 and not flagged and not low


def section_checks(
    ev: CaseEvidence, result: EngineResult, section: Section, names: Mapping[str, str]
) -> list[Check]:
    """One check per row of the section that ``names`` (row key -> check name) includes."""
    checks = [
        _row_check(ev, result, section, row, names[row.key])
        for row in section.rows
        if row.key in names
    ]
    return [c for c in checks if not _optional_and_absent(c)]


def counts(checks: Iterable[Check]) -> dict[str, int]:
    out = {s.value: 0 for s in CheckStatus}
    for c in checks:
        out[c.status.value] += 1
    return out
