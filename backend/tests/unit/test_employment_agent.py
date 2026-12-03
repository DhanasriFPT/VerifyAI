"""Employment Agent: entered history against letters and resume; gaps, overlaps, duration."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from tests.unit.test_agent_framework import CASE, evidence
from tests.unit.test_discrepancy_rules import EMP, degree, doc, letter
from verifyai.modules.agents.base import AgentContext, AgentResult, check_result
from verifyai.modules.agents.domain import AgentStatus, AgentType, FindingLabel
from verifyai.modules.agents.employment import EmploymentVerificationAgent
from verifyai.modules.agents.orchestrator import execute
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence, DeclaredEmployment, evaluate

L = FindingLabel
NEXT = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 1, 2), date(2026, 1, 31))


def run(ev: CaseEvidence) -> AgentResult:
    return check_result(EmploymentVerificationAgent().run(AgentContext(uuid.uuid4(), ev)))


def check(r: AgentResult, name: str, subject: str = "emp-1") -> dict[str, Any]:
    return next(
        c for c in r.output["checks"] if c["check"] == name and c["subject_id"] == subject
    )


def statuses(r: AgentResult, subject: str = "emp-1") -> dict[str, str]:
    return {c["check"]: c["status"] for c in r.output["checks"] if c["subject_id"] == subject}


def test_everything_agrees() -> None:
    r = run(evidence(letter()))
    assert r.status is AgentStatus.COMPLETED and r.summary == "Employment evidence is consistent."
    assert set(statuses(r)) == {"EMPLOYER", "EMPLOYEE_ID", "DESIGNATION", "START_DATE",
                                "END_DATE", "EMPLOYMENT_DURATION"}  # fmt: skip
    assert set(statuses(r).values()) == {"MATCH"}
    assert check(r, "EMPLOYMENT_DURATION")["candidate_value"] == "2 years 11 months"


@pytest.mark.parametrize(
    ("field", "value", "name"),
    [
        ("employerName", "Other Systems Ltd", "EMPLOYER"),
        ("designation", "Intern", "DESIGNATION"),
        ("startDate", "10-06-2022", "START_DATE"),
        ("endDate", "20-06-2024", "END_DATE"),
        ("employeeId", "XYZ-1", "EMPLOYEE_ID"),
    ],
)
def test_each_difference(field: str, value: str, name: str) -> None:
    r = run(evidence(letter(**{field: value})))
    assert r.summary == "Submitted employment evidence contains discrepancies."
    c = check(r, name)
    assert (c["status"], c["evidence_value"]) == ("DISCREPANCY", value)
    (f,) = [f for f in r.findings if f.label is L.DISCREPANCY]
    assert f.check == name and len(f.evidence) == 2


def test_duration_differs_with_the_dates_but_is_reported_once() -> None:
    r = run(evidence(letter(endDate="20-06-2024")))
    c = check(r, "EMPLOYMENT_DURATION")
    assert (c["status"], c["candidate_value"], c["evidence_value"]) == (
        "DISCREPANCY",
        "2 years 11 months",
        "2 years 5 months",
    )
    assert [f.check for f in r.findings if f.label is L.DISCREPANCY] == ["END_DATE"]


def test_no_duration_for_a_current_job() -> None:
    r = run(evidence(letter(endDate=None), employments=(replace(EMP, end_date=None),)))
    assert "EMPLOYMENT_DURATION" not in statuses(r)


@pytest.mark.parametrize("t", [E.OFFER_LETTER, E.RELIEVING_LETTER, E.EXPERIENCE_LETTER, E.PAYSLIP])
def test_every_letter_type_is_used(t: E) -> None:
    fields = {"employerName": "Other Systems Ltd", "employeeId": "ABC-77",
              "designation": "Senior QA Engineer", "startDate": "10-01-2022",
              "endDate": "20-12-2024", "payPeriod": "Mar 2023"}  # fmt: skip
    r = run(evidence(doc(t, fields, emp="emp-1")))
    assert check(r, "EMPLOYER")["status"] == "DISCREPANCY"


def test_resume_is_compared_but_is_not_a_supporting_document() -> None:
    cv = doc(E.RESUME, {"employerName": "ABC Technologies Pvt Ltd", "designation": "Intern"})
    r = run(evidence(cv))
    assert statuses(r)["DESIGNATION"] == "DISCREPANCY"
    assert statuses(r)["SUPPORTING_DOCUMENT"] == "MISSING_EVIDENCE"


def test_gap_needs_an_explanation_and_is_not_a_discrepancy() -> None:
    later = replace(NEXT, start_date=date(2025, 6, 1))
    r = run(evidence(letter(), doc(E.EXPERIENCE_LETTER, {
        "employerName": "Next Co Ltd", "designation": "Lead", "startDate": "01-06-2025",
        "endDate": "31-01-2026"}, emp="emp-2"), employments=(EMP, later)))  # fmt: skip
    c = check(r, "EMPLOYMENT_GAP", "emp-2")
    assert c["status"] == "INSUFFICIENT_INFORMATION" and "explanation" in c["explanation"]
    f = next(f for f in r.findings if f.check == "EMPLOYMENT_GAP")
    assert f.recommendation == "REQUEST_CLARIFICATION" and len(f.evidence) == 2
    assert r.summary.startswith("Some employment details need an explanation")


def test_overlap() -> None:
    other = replace(NEXT, start_date=date(2024, 6, 1))
    r = run(evidence(letter(), employments=(EMP, other)))
    assert check(r, "EMPLOYMENT_OVERLAP", "emp-2")["status"] == "DISCREPANCY"


def test_employment_without_any_document() -> None:
    r = run(evidence(letter(), employments=(EMP, NEXT)))
    assert statuses(r, "emp-2") == {"SUPPORTING_DOCUMENT": "MISSING_EVIDENCE"}
    assert statuses(r)["EMPLOYER"] == "MATCH"


def test_required_letter_is_reported_once_per_employment() -> None:
    r = run(
        evidence(
            letter(),
            employments=(EMP, NEXT),
            required_types=frozenset({E.EXPERIENCE_LETTER}),
        )
    )
    missing = [f for f in r.findings if f.label is L.MISSING_EVIDENCE]
    assert [f.subject_id for f in missing] == ["emp-2"]
    assert "experience letter" in missing[0].explanation


def test_unreadable_letter_is_not_a_difference() -> None:
    d = doc(E.EXPERIENCE_LETTER, {"employerName": "Other Ltd"}, emp="emp-1", quality="UNREADABLE")
    r = run(evidence(d))
    assert not any(f.label is L.DISCREPANCY for f in r.findings)
    assert statuses(r)["EMPLOYER"] == "INSUFFICIENT_INFORMATION"


def test_optional_employee_id_is_not_asked_for() -> None:
    r = run(evidence(letter(), employments=(replace(EMP, employee_id=None),)))
    assert "EMPLOYEE_ID" not in statuses(r)
    assert r.summary == "Employment evidence is consistent."


def test_letter_from_an_employer_that_was_not_entered() -> None:
    stray = doc(E.EXPERIENCE_LETTER, {"employerName": "Unknown Ltd", "designation": "Dev"})
    r = run(evidence(stray, employments=(EMP, NEXT)))
    (f,) = [f for f in r.findings if f.check == "DOCUMENT_ASSOCIATION"]
    assert r.output["unplaced_documents"] == [f.subject_id] == [stray.document_id]


def test_agrees_with_the_comparison_rules() -> None:
    ev = evidence(
        letter(designation="Intern", startDate=None, endDate="01-01-2023"),
        degree(),
        employments=(EMP, replace(NEXT, start_date=date(2025, 9, 1))),
    )
    rule = sorted(f.explanation for f in evaluate(ev).findings
                  if f.subject_type.value == "EMPLOYMENT")  # fmt: skip
    agent = sorted(
        f.explanation
        for f in run(ev).findings
        if f.label is not L.MATCH
        and not f.explanation.startswith(("There was no second value", "No employment document"))
    )
    assert rule and agent == rule


def test_employer_names_are_data_even_when_quoted_in_an_explanation() -> None:
    a = replace(EMP, employer_name="Verified Genuine Systems")
    b = replace(NEXT, start_date=date(2024, 6, 1))
    ev = evidence(letter(employerName="Verified Genuine Systems"), employments=(a, b))
    (x,) = execute({AgentType.EMPLOYMENT: EmploymentVerificationAgent()}, CASE, ev,
                   values_reviewed=True)  # fmt: skip
    assert x.result.status is AgentStatus.COMPLETED, x.result


def test_never_claims_an_official_verification() -> None:
    for ev in (evidence(letter()), evidence(letter(designation="Intern"))):
        text = str(run(ev)).lower()
        for word in ("officially", " verified", "fake", "genuine", "fraud"):
            assert word not in text
