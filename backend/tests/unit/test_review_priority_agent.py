"""Review Priority Agent: orders review work, explains why, never decides about a person."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from tests.unit.test_agent_framework import CASE, A, FakeAgent, S, evidence, finding, ref
from tests.unit.test_discrepancy_rules import EMP, degree, doc, letter
from verifyai.modules.agents.base import AgentResult
from verifyai.modules.agents.domain import FindingLabel
from verifyai.modules.agents.orchestrator import execute
from verifyai.modules.agents.priority import NOTE, Priority, assess
from verifyai.modules.agents.registry import build_registry
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence

L = FindingLabel
LOW, MEDIUM, HIGH = Priority.LOW, Priority.MEDIUM, Priority.HIGH


def run(ev: CaseEvidence, **broken: Any) -> AgentResult:
    reg: dict[Any, Any] = dict(build_registry())
    for name, error in broken.items():
        reg[A(name)] = FakeAgent(A(name), error)
    return {x.agent: x.result for x in execute(reg, CASE, ev, values_reviewed=True)}[
        A.REVIEW_PRIORITY
    ]


def priority(r: AgentResult) -> str:
    assert r.status is S.COMPLETED, r
    return str(r.output["review_priority"])


def test_consistent_evidence_is_low_and_says_why() -> None:
    r = run(evidence(letter(), degree()))
    assert priority(r) == LOW and r.output["items"] == []
    assert r.summary == (
        "Low review priority. No differences or missing documents were found."
    )


def test_name_format_variation_is_low() -> None:
    r = run(evidence(letter(candidateName="Synthetic C Candidate"), degree()))
    assert priority(r) == LOW and "1 value is written differently." in r.output["reasons"]


def test_name_variation_on_several_documents_is_medium() -> None:
    n = "Synthetic C Candidate"
    r = run(evidence(letter(candidateName=n), degree(candidateName=n)))
    assert priority(r) == MEDIUM
    assert r.output["items"][0]["reason"].startswith("The same kind of variation")


def test_name_variation_read_with_low_confidence_is_medium() -> None:
    assert assess(finding(L.MINOR_VARIATION, confidence=0.4)).priority is MEDIUM


def test_employment_date_inconsistency_is_medium() -> None:
    r = run(evidence(letter(endDate="20-06-2024"), degree()))
    assert priority(r) == MEDIUM
    assert r.output["reasons"] == [
        "1 important difference was found between submitted sources."
    ]


def test_multiple_important_contradictions_are_high() -> None:
    r = run(evidence(letter(endDate="20-06-2024"), degree(graduationYear="2020")))
    assert priority(r) == HIGH
    assert r.output["reasons"] == [
        "2 important differences were found between submitted sources."
    ]


def test_small_differences_alone_do_not_become_high() -> None:
    other = replace(EMP, id="emp-2", start_date=date(2024, 6, 1), end_date=date(2025, 1, 1),
                    employer_name="Side Co Ltd", employee_id=None)  # fmt: skip
    side = doc(E.EXPERIENCE_LETTER, {"employerName": "Side Co Ltd",
               "designation": "Senior QA Engineer", "startDate": "01-06-2024",
               "endDate": "01-01-2025"}, emp="emp-2")  # fmt: skip
    r = run(evidence(letter(designation="Intern"), side, degree(specialization="History"),
                     employments=(EMP, other)))  # fmt: skip
    assert priority(r) == LOW
    assert r.output["reasons"] == ["3 smaller differences were found."]


def test_required_document_missing_is_medium() -> None:
    r = run(evidence(letter(), required_types=frozenset({E.DEGREE_CERTIFICATE})))
    assert priority(r) == MEDIUM and "1 document is missing." in r.output["reasons"]


def test_unreadable_document_is_medium() -> None:
    bad = doc(E.DEGREE_CERTIFICATE, {}, edu="edu-1", quality="UNREADABLE")
    assert priority(run(evidence(letter(), bad))) == MEDIUM


def test_failed_agent_raises_the_priority() -> None:
    r = run(evidence(letter(), degree()), EDUCATION=RuntimeError("x"))
    assert priority(r) == MEDIUM
    assert r.output["reasons"] == [
        "A person must check what was not covered: Education Agent."
    ]


def test_skipped_when_there_are_no_combined_findings() -> None:
    r = run(evidence(letter(), degree()), DISCREPANCY=RuntimeError("x"))
    assert r.status is S.SKIPPED and not r.output


def test_items_are_ordered_and_every_item_has_a_reason() -> None:
    r = run(
        evidence(
            letter(designation="Intern", endDate="20-06-2024"),
            degree(graduationYear="2020"),
            required_types=frozenset({E.MARKSHEET}),
        )
    )
    items = r.output["items"]
    assert [i["priority"] for i in items] == [MEDIUM, MEDIUM, MEDIUM, LOW]
    assert all(i["reason"] and i["finding"] for i in items)
    # The findings stay with the Discrepancy Agent: they are not stored twice.
    assert r.findings == ()


@pytest.mark.parametrize("label", list(L))
def test_every_label_has_a_priority(label: FindingLabel) -> None:
    if label is L.MATCH:
        return
    item = assess(finding(label, evidence=(ref("a"), ref("b"))))
    assert item.priority in set(Priority) and item.reason


def test_no_employment_decision_and_no_rating_of_the_person() -> None:
    assert {p.value for p in Priority} == {
        "LOW_REVIEW_PRIORITY",
        "MEDIUM_REVIEW_PRIORITY",
        "HIGH_REVIEW_PRIORITY",
    }
    for ev in (
        evidence(letter(), degree()),
        evidence(letter(endDate="20-06-2024"), degree(degree="MBA")),
    ):
        r = run(ev)
        assert r.output["note"] == NOTE
        text = str(r).lower()
        for word in ("hire", "reject", "eligible", "risk", "score", "trust", "fraud"):
            assert word not in text
