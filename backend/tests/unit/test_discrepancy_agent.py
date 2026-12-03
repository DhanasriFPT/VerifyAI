"""Discrepancy Agent: one evidence-backed list from all agents; the specification's cases."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from tests.unit.test_agent_framework import CASE, A, FakeAgent, S, evidence
from tests.unit.test_discrepancy_rules import EDU, EMP, degree, doc, letter
from verifyai.modules.agents.base import AgentOutputError, AgentResult, check_result
from verifyai.modules.agents.domain import FindingLabel
from verifyai.modules.agents.orchestrator import execute
from verifyai.modules.agents.registry import build_registry
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence, DeclaredEducation, evaluate

L = FindingLabel


def run(ev: CaseEvidence, **broken: Any) -> AgentResult:
    reg: dict[Any, Any] = dict(build_registry())
    for name, error in broken.items():
        reg[A(name)] = FakeAgent(A(name), error)
    results = {x.agent: x.result for x in execute(reg, CASE, ev, values_reviewed=True)}
    return results[A.DISCREPANCY]


def kinds(r: AgentResult) -> list[tuple[str, str]]:
    return sorted((f.check, f.label.value) for f in r.findings)


def test_case_1_all_evidence_consistent() -> None:
    r = run(evidence(letter(), degree()))
    assert r.status is S.COMPLETED and r.findings == ()
    assert r.output["counts"]["MATCH"] > 5
    assert r.summary.startswith("0 discrepancies, 0 minor variations, 0 missing documents")


def test_case_2_education_year() -> None:
    r = run(evidence(letter(), degree(graduationYear="2020")))
    (e,) = r.output["findings"]
    assert (e["finding"], e["classification"]) == ("GRADUATION_YEAR", "DISCREPANCY")
    assert (e["source_a"], e["value_a"]) == ("Candidate declared", "2019")
    assert (e["source_b"], e["value_b"]) == ("Degree certificate", "2020")
    assert e["explanation"] and e["confidence"] == 0.95
    assert r.summary.startswith("1 discrepancy,")


def test_case_3_employment_date() -> None:
    r = run(evidence(letter(endDate="20-06-2024"), degree()))
    assert kinds(r) == [("END_DATE", "DISCREPANCY")]


def test_case_4_name_variation_is_reported_once() -> None:
    r = run(evidence(letter(candidateName="Synthetic C Candidate"), degree()))
    assert kinds(r) == [("NAME", "MINOR_VARIATION")]


def test_case_5_missing_degree_certificate_is_reported_once() -> None:
    ev = evidence(letter(), required_types=frozenset({E.DEGREE_CERTIFICATE}))
    r = run(ev)
    assert kinds(r) == [("REQUIRED_DOCUMENT", "MISSING_EVIDENCE")]
    assert r.findings[0].evidence[0].value == "Degree certificate"
    # Not required, but entered without any document: still reported.
    assert kinds(run(evidence(letter()))) == [("SUPPORTING_DOCUMENT", "MISSING_EVIDENCE")]


def test_missing_documents_of_several_entries_stay_separate() -> None:
    other = DeclaredEducation("edu-2", "Other School", "M.Tech", 2022)
    ev = evidence(
        letter(), educations=(EDU, other), required_types=frozenset({E.DEGREE_CERTIFICATE})
    )
    assert kinds(run(ev)) == [
        ("REQUIRED_DOCUMENT", "MISSING_EVIDENCE"),
        ("SUPPORTING_DOCUMENT", "MISSING_EVIDENCE"),
        ("SUPPORTING_DOCUMENT", "MISSING_EVIDENCE"),
    ]


def test_case_6_multiple_discrepancies_most_important_first() -> None:
    r = run(
        evidence(
            letter(designation="Intern", candidateName="Synthetic C Candidate"),
            degree(graduationYear="2020"),
            required_types=frozenset({E.MARKSHEET}),
        )
    )
    assert [f.label for f in r.findings] == [
        L.DISCREPANCY, L.DISCREPANCY, L.MISSING_EVIDENCE, L.MINOR_VARIATION,
    ]  # fmt: skip
    assert r.output["counts"]["DISCREPANCY"] == 2


def test_case_7_unreadable_document() -> None:
    bad = doc(E.DEGREE_CERTIFICATE, {}, edu="edu-1", quality="UNREADABLE")
    r = run(evidence(letter(), bad))
    assert ("DOCUMENT_READABILITY", "INSUFFICIENT_INFORMATION") in kinds(r)
    assert not any(f.label is L.DISCREPANCY for f in r.findings)


def test_case_8_failed_agent_is_named_and_its_area_is_not_judged() -> None:
    r = run(evidence(letter(designation="Intern"), degree(graduationYear="2020")),
            EDUCATION=RuntimeError("x"))  # fmt: skip
    assert kinds(r) == [("DESIGNATION", "DISCREPANCY")]
    assert r.output["not_covered"] == ["EDUCATION"]
    assert "Not covered, because there is no result: Education Agent." in r.summary


def test_wrong_document_type_names_both_sides() -> None:
    d = replace(degree(), classified_type="PAYSLIP")
    r = run(evidence(letter(), d))
    f = next(f for f in r.findings if f.check == "DOCUMENT_TYPE")
    assert f.label is L.DISCREPANCY
    assert [e.value for e in f.evidence] == ["Degree certificate", "Payslip"]


def test_gap_is_kept_when_there_are_no_employment_documents() -> None:
    later = replace(EMP, id="emp-2", start_date=date(2025, 9, 1), end_date=None)
    r = run(evidence(degree(), employments=(EMP, later)))
    assert ("EMPLOYMENT_GAP", "INSUFFICIENT_INFORMATION") in kinds(r)


def test_document_without_any_entered_employment_does_not_fail() -> None:
    r = run(evidence(letter(), degree(), employments=()))
    assert r.status is S.COMPLETED
    assert ("DOCUMENT_ASSOCIATION", "INSUFFICIENT_INFORMATION") in kinds(r)


@pytest.mark.parametrize(
    "ev",
    [
        evidence(letter(), degree()),
        evidence(letter(employerName="Other Ltd", endDate=None), degree(degree="MBA")),
        evidence(letter(), required_types=frozenset(E)),
        evidence(),
    ],
)
def test_nothing_is_lost_and_everything_has_evidence(ev: CaseEvidence) -> None:
    reg = build_registry()
    results = {x.agent: x.result for x in execute(reg, CASE, ev, values_reviewed=True)}
    r = results[A.DISCREPANCY]
    assert r.status is S.COMPLETED
    texts = [f.explanation for f in r.findings]
    assert all(f.explanation in texts for f in evaluate(ev).findings)
    assert len({(f.subject_type, f.subject_id, f.field_name, f.explanation)
                for f in r.findings}) == len(r.findings)  # fmt: skip
    for f in r.findings:
        need = 2 if f.label in (L.DISCREPANCY, L.MINOR_VARIATION) else 1
        assert len(f.evidence) >= need and f.explanation


@pytest.mark.parametrize(
    "text",
    [
        "AI thinks this document is suspicious.",
        "The certificate looks suspicious.",
        "We suspect a problem.",
    ],
)
def test_opinions_are_refused(text: str) -> None:
    with pytest.raises(AgentOutputError):
        check_result(AgentResult(S.COMPLETED, text))
