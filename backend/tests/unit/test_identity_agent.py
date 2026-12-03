"""Identity Agent: names and dates of birth across sources; neutral wording; same as the rules."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

import pytest

from tests.unit.test_agent_framework import evidence
from tests.unit.test_discrepancy_rules import PROFILE, degree, doc, fld, letter
from verifyai.modules.agents.base import AgentContext, AgentResult, check_result
from verifyai.modules.agents.domain import AgentStatus, FindingLabel
from verifyai.modules.agents.identity import IdentityConsistencyAgent
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence, evaluate

PRIYA = replace(PROFILE, full_name="Priya Sharma")
L = FindingLabel


def id_card(name: str = "Priya Sharma", dob: str | None = "12/04/1995") -> Any:
    return doc(E.IDENTITY_DOCUMENT, {"candidateName": name, "dateOfBirth": dob})


def run(ev: CaseEvidence) -> AgentResult:
    return check_result(IdentityConsistencyAgent().run(AgentContext(uuid.uuid4(), ev)))


def check(r: AgentResult, name: str) -> dict[str, Any]:
    return next(c for c in r.output["checks"] if c["check"] == name)


def labels(r: AgentResult, name: str) -> list[FindingLabel]:
    return [f.label for f in r.findings if f.check == name]


def test_everything_agrees() -> None:
    r = run(evidence(id_card(), degree(candidateName="Priya Sharma"), profile=PRIYA))
    assert r.status is AgentStatus.COMPLETED
    assert r.summary == "Submitted identity information is consistent."
    assert check(r, "NAME")["status"] == check(r, "DATE_OF_BIRTH")["status"] == "MATCH"
    assert check(r, "NAME")["recommendation"] == "NO_ACTION_NEEDED"
    assert {f.label for f in r.findings} == {L.MATCH}
    assert all(len(f.evidence) >= 2 for f in r.findings)


def test_specified_example_name_variation() -> None:
    r = run(
        evidence(
            degree(candidateName="Priya Sharma"),
            letter(candidateName="Priya S Sharma"),
            profile=PRIYA,
        )
    )
    c = check(r, "NAME")
    assert (c["status"], c["recommendation"]) == ("VARIATION_DETECTED", "REVIEW_REQUIRED")
    assert [(v["source"], v["value"]) for v in c["values"]] == [
        ("Candidate declared", "Priya Sharma"),
        ("Degree certificate", "Priya Sharma"),
        ("Experience letter", "Priya S Sharma"),
    ]
    (f,) = r.findings
    assert f.label is L.MINOR_VARIATION and f.recommendation == "MANUAL_REVIEW_REQUIRED"
    assert [e.value for e in f.evidence] == ["Priya Sharma", "Priya S Sharma"]
    assert f.confidence == 0.95


def test_different_name_is_a_discrepancy() -> None:
    r = run(evidence(id_card("Anita Verma"), profile=PRIYA))
    assert check(r, "NAME")["status"] == "DISCREPANCY"
    assert L.DISCREPANCY in labels(r, "NAME")
    assert r.summary == "Submitted identity information contains differences to review."


def test_declared_other_name_matches() -> None:
    p = replace(PRIYA, other_names="Priya Nair")
    r = run(evidence(id_card("Priya Nair"), profile=p))
    assert check(r, "NAME")["status"] == "MATCH"


def test_capital_letters_do_not_matter() -> None:
    r = run(evidence(id_card("PRIYA SHARMA"), profile=PRIYA))
    assert check(r, "NAME")["status"] == "MATCH"


def test_different_date_of_birth() -> None:
    r = run(evidence(id_card(dob="13/04/1995"), profile=PRIYA))
    assert check(r, "DATE_OF_BIRTH")["status"] == "DISCREPANCY"
    assert check(r, "NAME")["status"] == "MATCH"
    f = next(f for f in r.findings if f.label is L.DISCREPANCY)
    assert [e.value for e in f.evidence] == ["1995-04-12", "13/04/1995"]


def test_missing_value_is_not_a_difference() -> None:
    r = run(evidence(id_card(dob=None), profile=PRIYA))
    c = check(r, "DATE_OF_BIRTH")
    assert c["status"] == "INSUFFICIENT_INFORMATION"
    assert L.DISCREPANCY not in labels(r, "DATE_OF_BIRTH")
    assert r.summary.startswith("There was not enough information")


def test_low_confidence_value_is_pointed_out() -> None:
    d = doc(E.IDENTITY_DOCUMENT, {"candidateName": fld("candidateName", "Priya Sharma", conf=0.3)})
    r = run(evidence(d, profile=PRIYA))
    assert set(labels(r, "NAME")) == {L.MATCH, L.INSUFFICIENT_INFORMATION}
    assert check(r, "NAME")["status"] == "INSUFFICIENT_INFORMATION"


def test_unreadable_document_gives_no_value() -> None:
    d = doc(E.IDENTITY_DOCUMENT, {"candidateName": "Someone Else"}, quality="UNREADABLE")
    r = run(evidence(d, id_card(), profile=PRIYA))
    assert check(r, "NAME")["status"] == "MATCH"
    assert "Someone Else" not in str(r)


def test_uan_is_compared_on_its_last_digits_and_stays_masked() -> None:
    d = doc(E.UAN_EPFO_EVIDENCE, {"maskedUan": "XXXXXXXX9999"})
    r = run(evidence(d, id_card(), profile=PRIYA))
    assert check(r, "UAN_LAST_DIGITS")["status"] == "DISCREPANCY"
    assert all((v["value"] or "").startswith("XXXX") for v in
               check(r, "UAN_LAST_DIGITS")["values"])  # fmt: skip


def test_address_is_listed_as_not_compared() -> None:
    assert run(evidence(id_card(), profile=PRIYA)).output["not_compared"] == ["ADDRESS"]


def test_agrees_with_the_comparison_rules() -> None:
    ev = evidence(id_card("P Sharma", "01/01/1990"), letter(), degree(), profile=PRIYA)
    rule = [
        (f.field_name, f.explanation)
        for f in evaluate(ev).findings
        if f.subject_type.value == "PROFILE"
    ]
    agent = [(f.field_name, f.explanation) for f in run(ev).findings if f.label is not L.MATCH]
    assert rule and sorted(agent) == sorted(rule)


@pytest.mark.parametrize("name", ["Genuine Forged", "Fraud Verified", "Reject Cheat"])
def test_any_name_is_data(name: str) -> None:
    p = replace(PRIYA, full_name=name)
    r = run(evidence(id_card("Priya Sharma"), profile=p))
    assert check(r, "NAME")["status"] == "DISCREPANCY"


def test_never_claims_a_proof_of_identity() -> None:
    for ev in (
        evidence(id_card(), profile=PRIYA),
        evidence(id_card("Anita Verma", "01/01/1990"), profile=PRIYA),
    ):
        text = str(run(ev)).lower()
        for word in ("fraud", "verified", "genuine", "fake", "impostor", "proves"):
            assert word not in text
