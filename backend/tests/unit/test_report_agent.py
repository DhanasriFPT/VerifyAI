"""Report Agent: all specified sections, the required notice, never an official claim."""

from __future__ import annotations

from typing import Any

import pytest

from tests.unit.test_agent_framework import CASE, A, FakeAgent, S, evidence
from tests.unit.test_discrepancy_rules import degree, doc, letter
from tests.unit.test_document_agent import reading
from verifyai.ai.language_policy import find_violations
from verifyai.modules.agents.base import AgentResult
from verifyai.modules.agents.orchestrator import execute
from verifyai.modules.agents.registry import build_registry
from verifyai.modules.agents.report_agent import ANALYSIS_NOTICE
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence


def run(ev: CaseEvidence, **broken: Any) -> AgentResult:
    reg: dict[Any, Any] = dict(build_registry())
    for name, error in broken.items():
        reg[A(name)] = FakeAgent(A(name), error)
    runs = execute(reg, CASE, ev, values_reviewed=True, readings=(reading(),))
    return {x.agent: x.result for x in runs}[A.REPORT]


def test_every_agent_is_installed() -> None:
    assert set(build_registry()) == set(A)


def test_all_sections_and_the_notice() -> None:
    r = run(evidence(letter(), degree(graduationYear="2020")))
    assert r.status is S.COMPLETED, r
    o = r.output
    assert o["title"] == "AI-Assisted Preliminary BGV Report"
    assert o["notice"] == ANALYSIS_NOTICE
    assert ANALYSIS_NOTICE == (
        "AI-Assisted Preliminary Review. "
        "Not an official government or third-party BGV verification."
    )
    for key in ("documents_reviewed", "checks_performed", "identity_consistency",
                "education_consistency", "employment_consistency", "discrepancies",
                "missing_evidence", "review_priority", "ai_explanation"):  # fmt: skip
        assert key in o, key
    assert o["documents_reviewed"] == [
        {"document": "Experience letter", "readable": True, "warnings": 0}
    ]
    assert [c["status"] for c in o["checks_performed"]] == ["COMPLETED"] * 6
    (d,) = o["discrepancies"]
    assert d["finding"] == "GRADUATION_YEAR" and d["values"]["subject"] == "B.Tech"
    assert [s["value"] for s in d["values"]["sources"]] == ["2019", "2020"]
    assert o["review_priority"]["priority"] == "MEDIUM_REVIEW_PRIORITY"
    assert "A person reviews every finding" in o["ai_explanation"]
    assert o["education_consistency"]["checks"]


def test_missing_evidence_is_its_own_section() -> None:
    o = run(evidence(letter(), required_types=frozenset({E.DEGREE_CERTIFICATE}))).output
    assert [m["finding"] for m in o["missing_evidence"]] == ["REQUIRED_DOCUMENT"]
    assert o["discrepancies"] == []
    assert o["education_consistency"]["status"] == "INSUFFICIENT_EVIDENCE"


def test_failed_agents_are_shown() -> None:
    o = run(evidence(letter(), degree()), EDUCATION=RuntimeError("x")).output
    assert o["education_consistency"]["status"] == "ERROR"
    o = run(evidence(letter(), degree()), REVIEW_PRIORITY=RuntimeError("x")).output
    assert o["review_priority"] is None
    assert "A review priority is not available." in o["ai_explanation"]
    assert run(evidence(letter()), DISCREPANCY=RuntimeError("x")).status is S.SKIPPED


@pytest.mark.parametrize(
    "ev",
    [
        evidence(letter(), degree()),
        evidence(letter(endDate="20-06-2024", designation="Intern"), degree(degree="MBA")),
        evidence(letter(candidateName="Synthetic C Candidate"), degree()),
        evidence(letter(), required_types=frozenset(E)),
        evidence(letter(), doc(E.MARKSHEET, {}, quality="UNREADABLE")),
    ],
)
def test_wording(ev: CaseEvidence) -> None:
    r = run(ev)
    assert r.status is S.COMPLETED
    text = str(r.output).replace(ANALYSIS_NOTICE, "")
    assert not find_violations(text)
    for word in ("officially", "eligible", "hire", "suspicious"):
        assert word not in text.lower()


def test_names_are_data() -> None:
    r = run(evidence(letter(employerName="Verified Genuine Ltd"),
                     degree(institution="Fake Reject College")))  # fmt: skip
    assert r.status is S.COMPLETED, r
