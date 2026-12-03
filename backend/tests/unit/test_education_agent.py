"""Education Agent: entered details against certificate, marksheet and resume."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

import pytest

from tests.unit.test_agent_framework import evidence
from tests.unit.test_discrepancy_rules import EDU, degree, doc, letter
from verifyai.modules.agents.base import AgentContext, AgentResult, check_result
from verifyai.modules.agents.domain import AgentStatus, FindingLabel
from verifyai.modules.agents.education import EducationVerificationAgent
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence, DeclaredEducation, evaluate

L = FindingLabel


def run(ev: CaseEvidence) -> AgentResult:
    return check_result(EducationVerificationAgent().run(AgentContext(uuid.uuid4(), ev)))


def check(r: AgentResult, name: str) -> dict[str, Any]:
    return next(c for c in r.output["checks"] if c["check"] == name)


def statuses(r: AgentResult) -> dict[str, str]:
    return {c["check"]: c["status"] for c in r.output["checks"]}


def test_everything_agrees() -> None:
    r = run(evidence(degree()))
    assert r.status is AgentStatus.COMPLETED and r.summary == "Education evidence is consistent."
    assert set(statuses(r)) == {"CANDIDATE_NAME", "COLLEGE", "UNIVERSITY", "DEGREE",
                                "SPECIALIZATION", "GRADUATION_YEAR"}  # fmt: skip
    assert set(statuses(r).values()) == {"MATCH"}
    assert {f.label for f in r.findings} == {L.MATCH}


def test_specified_example_graduation_year() -> None:
    edu = replace(EDU, graduation_year=2021)
    r = run(evidence(degree(graduationYear="2020"), educations=(edu,)))
    c = check(r, "GRADUATION_YEAR")
    assert (c["candidate_value"], c["evidence_value"], c["status"]) == (
        "2021",
        "2020",
        "DISCREPANCY",
    )
    assert "2021" in c["explanation"] and "2020" in c["explanation"]
    assert c["recommendation"] == "REVIEW_REQUIRED"
    assert r.summary == "Submitted education evidence contains discrepancies."
    (f,) = [f for f in r.findings if f.label is L.DISCREPANCY]
    assert [e.value for e in f.evidence] == ["2021", "2020"]


@pytest.mark.parametrize(
    ("field", "value", "name"),
    [
        ("institution", "Another College", "COLLEGE"),
        ("university", "Another University", "UNIVERSITY"),
        ("degree", "Bachelor of Arts", "DEGREE"),
        ("specialization", "History", "SPECIALIZATION"),
    ],
)
def test_each_field_is_compared(field: str, value: str, name: str) -> None:
    r = run(evidence(degree(**{field: value})))
    assert statuses(r)[name] == "DISCREPANCY"
    assert [f.check for f in r.findings if f.label is L.DISCREPANCY] == [name]


def test_abbreviations_agree() -> None:
    # "B.Tech" / "Bachelor of Technology" and "CSE" / "Computer Science and Engineering"
    r = run(evidence(degree()))
    assert "format differences" in check(r, "DEGREE")["explanation"]


def test_marksheet_supports_but_its_year_is_not_the_graduation_year() -> None:
    m = doc(
        E.MARKSHEET,
        {"candidateName": "Synthetic Candidate", "institution": "Example Institute of Technology",
         "university": "Example University", "degree": "B.Tech", "graduationYear": "2017"},
        edu="edu-1",
    )  # fmt: skip
    r = run(evidence(m, degree()))
    assert statuses(r)["GRADUATION_YEAR"] == "MATCH"
    assert len(check(r, "DEGREE")["values"]) == 3


def test_missing_degree_certificate_with_resume_only() -> None:
    cv = doc(E.RESUME, {"candidateName": "Synthetic Candidate", "degree": "B.Tech",
                        "institution": "Example Institute of Technology"})  # fmt: skip
    r = run(evidence(cv))
    assert statuses(r)["SUPPORTING_DOCUMENT"] == "MISSING_EVIDENCE"
    assert statuses(r)["DEGREE"] == "MATCH"  # it agrees with the resume, which is shown
    (f,) = [f for f in r.findings if f.label is L.MISSING_EVIDENCE]
    assert f.recommendation == "REQUEST_MISSING_DOCUMENT" and f.evidence[0].value == "B.Tech"
    assert r.summary == "Some education details could not be compared with a document."


def test_second_qualification_without_a_document() -> None:
    other = DeclaredEducation("edu-2", "Other School", "M.Tech", 2022, university="Other Uni")
    r = run(evidence(degree(), educations=(EDU, other)))
    mine = [c for c in r.output["checks"] if c["subject_id"] == "edu-2"]
    assert [(c["check"], c["status"]) for c in mine] == [
        ("SUPPORTING_DOCUMENT", "MISSING_EVIDENCE")
    ]
    assert statuses(r)["DEGREE"] == "MATCH"


def test_unreadable_certificate_is_not_a_difference() -> None:
    d = doc(E.DEGREE_CERTIFICATE, {"degree": "Bachelor of Arts"}, edu="edu-1",
            quality="UNREADABLE")  # fmt: skip
    r = run(evidence(d))
    assert statuses(r)["DEGREE"] == "INSUFFICIENT_INFORMATION"
    assert not any(f.label is L.DISCREPANCY for f in r.findings)


def test_value_missing_from_the_certificate() -> None:
    r = run(evidence(degree(graduationYear=None)))
    c = check(r, "GRADUATION_YEAR")
    assert c["status"] == "INSUFFICIENT_INFORMATION" and c["evidence_value"] is None


def test_name_difference_is_shown_but_reported_only_by_the_identity_agent() -> None:
    r = run(evidence(degree(candidateName="Someone Else"), letter()))
    c = check(r, "CANDIDATE_NAME")
    assert c["status"] == "DISCREPANCY"
    # Only education documents are used for this check.
    assert {v["source"] for v in c["values"]} == {"Candidate declared", "Degree certificate"}
    assert not any(f.check == "CANDIDATE_NAME" for f in r.findings)
    assert r.summary == "Submitted education evidence contains discrepancies."


def test_document_that_belongs_to_no_entry() -> None:
    other = DeclaredEducation("edu-2", "Other School", "M.Tech", 2022)
    stray = doc(E.DEGREE_CERTIFICATE, {"institution": "Unknown Academy", "degree": "MBA",
                                       "graduationYear": "2015"})  # fmt: skip
    r = run(evidence(stray, educations=(EDU, other)))
    (f,) = [f for f in r.findings if f.check == "DOCUMENT_ASSOCIATION"]
    assert r.output["unplaced_documents"] == [f.subject_id] == [stray.document_id]


def test_agrees_with_the_comparison_rules() -> None:
    ev = evidence(degree(degree="MBA", graduationYear="2001", institution=None, university=None))
    rule = sorted(
        (f.field_name, f.explanation)
        for f in evaluate(ev).findings
        if f.subject_type.value == "EDUCATION"
    )
    agent = sorted(
        (f.field_name, f.explanation)
        for f in run(ev).findings
        if f.label in (L.DISCREPANCY, L.INSUFFICIENT_INFORMATION)
        and not f.explanation.startswith("There was no second value")
    )
    assert rule and agent == rule


def test_never_claims_an_official_verification() -> None:
    for ev in (
        evidence(degree()),
        evidence(degree(degree="MBA", institution="Verified Fake College")),
    ):
        r = run(ev)
        wording = " ".join(
            [r.summary, r.output["note"], *(f.recommendation or "" for f in r.findings)]
        ).lower()
        for word in ("verified", "fake", "genuine", "fraud", "authentic"):
            assert word not in wording


def test_quoted_name_in_the_shown_check_is_data() -> None:
    r = run(evidence(degree(candidateName="Fraud Verified")))
    assert check(r, "CANDIDATE_NAME")["status"] == "DISCREPANCY"
