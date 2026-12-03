"""Agent framework and orchestrator: planning, isolation, dependencies, output rules."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.unit.test_discrepancy_rules import EDU, EMP, PROFILE, TODAY, degree, doc, letter
from verifyai.modules.agents.base import (
    Agent,
    AgentContext,
    AgentFinding,
    AgentOutputError,
    AgentResult,
    check_result,
)
from verifyai.modules.agents.domain import (
    AGENT_NAMES,
    DEPENDS_ON,
    PIPELINE,
    AgentStatus,
    AgentType,
    FindingLabel,
    downstream,
)
from verifyai.modules.agents.orchestrator import Decision, execute, plan
from verifyai.modules.agents.registry import build_registry
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CaseEvidence, EvidenceRef, EvidenceSource

A = AgentType
S = AgentStatus
CASE = uuid.uuid4()


def evidence(*docs: Any, **kw: Any) -> CaseEvidence:
    base: dict[str, Any] = {"today": TODAY, "profile": PROFILE, "employments": (EMP,),
                            "educations": (EDU,), "documents": docs}  # fmt: skip
    return CaseEvidence(**(base | kw))


def ref(value: str, source: EvidenceSource = EvidenceSource.DOCUMENT) -> EvidenceRef:
    return EvidenceRef(source=source, label="Synthetic source", value=value)


def finding(label: FindingLabel = FindingLabel.DISCREPANCY, **kw: Any) -> AgentFinding:
    base: dict[str, Any] = {"check": "GRADUATION_YEAR", "label": label,
                            "explanation": "The years differ.",
                            "evidence": (ref("2021", EvidenceSource.CANDIDATE_DECLARED),
                                         ref("2020"))}  # fmt: skip
    return AgentFinding(**(base | kw))


class FakeAgent(Agent):
    version = "test-v1"

    def __init__(self, agent_type: AgentType, outcome: Any = None) -> None:
        self.type = agent_type
        self.outcome = outcome
        self.seen: list[AgentContext] = []

    def run(self, ctx: AgentContext) -> AgentResult:
        self.seen.append(ctx)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome or AgentResult(S.COMPLETED, "Done.")


def agents(**outcomes: Any) -> dict[AgentType, FakeAgent]:
    return {a: FakeAgent(a, outcomes.get(a.value)) for a in A}


def statuses(reg: Any, ev: CaseEvidence, **kw: Any) -> dict[AgentType, AgentStatus]:
    kw.setdefault("values_reviewed", True)
    return {x.agent: x.result.status for x in execute(reg, CASE, ev, **kw)}


def decisions(ev: CaseEvidence, reviewed: bool = True) -> dict[AgentType, Decision]:
    return {s.agent: s.decision for s in plan(ev, values_reviewed=reviewed)}


def test_dependencies_come_earlier_in_the_pipeline() -> None:
    assert set(AGENT_NAMES) == set(DEPENDS_ON) == set(PIPELINE) == set(A)
    for i, a in enumerate(PIPELINE):
        assert all(d in PIPELINE[:i] for d in DEPENDS_ON[a])
    assert downstream(A.EDUCATION) == {A.EDUCATION, A.DISCREPANCY, A.REVIEW_PRIORITY, A.REPORT}
    assert downstream(A.REPORT) == {A.REPORT}


def test_registry_keys_match_agent_types() -> None:
    assert all(k is a.type for k, a in build_registry().items())


def test_all_agents_run_when_evidence_exists() -> None:
    reg = agents()
    assert set(statuses(reg, evidence(letter(), degree())).values()) == {S.COMPLETED}
    assert all(len(a.seen) == 1 for a in reg.values())
    assert set(reg[A.REPORT].seen[0].results) == set(A) - {A.REPORT}


def test_no_education_document_means_insufficient_evidence_and_no_call() -> None:
    reg = agents()
    got = statuses(reg, evidence(letter()))
    assert got[A.EDUCATION] is S.INSUFFICIENT_EVIDENCE and not reg[A.EDUCATION].seen
    assert got[A.EMPLOYMENT] is S.COMPLETED and got[A.DISCREPANCY] is S.COMPLETED


@pytest.mark.parametrize(
    ("ev", "expected"),
    [
        (evidence(), {A.DOCUMENT, A.IDENTITY, A.EDUCATION, A.EMPLOYMENT}),
        (evidence(degree()), {A.EMPLOYMENT}),
        (evidence(letter(), degree(), profile=None), {A.IDENTITY}),
        (evidence(letter(), degree(), educations=()), {A.EDUCATION}),
        (evidence(letter(), degree(), employments=()), {A.EMPLOYMENT}),
    ],
)
def test_missing_evidence(ev: CaseEvidence, expected: set[AgentType]) -> None:
    got = {a for a, d in decisions(ev).items() if d is Decision.INSUFFICIENT_EVIDENCE}
    assert got == expected


def test_unreadable_document_is_not_evidence() -> None:
    d = doc(E.DEGREE_CERTIFICATE, {}, edu="edu-1", quality="UNREADABLE")
    got = decisions(evidence(d))
    assert got[A.EDUCATION] is Decision.INSUFFICIENT_EVIDENCE
    assert got[A.DOCUMENT] is Decision.RUN  # it reports the unreadable document


def test_resume_counts_only_for_what_it_states() -> None:
    name = {"candidateName": "Synthetic Candidate"}
    got = decisions(evidence(doc(E.RESUME, dict(name))))
    assert got[A.EDUCATION] is got[A.EMPLOYMENT] is Decision.INSUFFICIENT_EVIDENCE
    got = decisions(evidence(doc(E.RESUME, {**name, "degree": "B.Tech"})))
    assert got[A.EDUCATION] is Decision.RUN
    assert got[A.EMPLOYMENT] is Decision.INSUFFICIENT_EVIDENCE


def test_comparison_waits_for_the_human_check_of_extracted_values() -> None:
    reg = agents()
    ev = evidence(letter(), degree())
    assert statuses(reg, ev, values_reviewed=False) == {A.DOCUMENT: S.COMPLETED}
    waiting = {a for a, d in decisions(ev, False).items() if d is Decision.WAITING_FOR_REVIEW}
    assert waiting == set(A) - {A.DOCUMENT}


def test_one_failing_agent_does_not_stop_the_others(caplog: Any) -> None:
    reg = agents(EDUCATION=RuntimeError("Synthetic Candidate 2021"))
    runs = {x.agent: x.result for x in execute(reg, CASE, evidence(letter(), degree()),
                                              values_reviewed=True)}  # fmt: skip
    assert runs[A.EDUCATION].status is S.ERROR and runs[A.EDUCATION].error == "RuntimeError"
    assert {r.status for a, r in runs.items() if a is not A.EDUCATION} == {S.COMPLETED}
    # The exception text may quote candidate data: it is neither stored nor logged.
    assert "Synthetic Candidate" not in str(runs[A.EDUCATION]) + caplog.text


def test_later_agents_are_skipped_when_what_they_need_failed() -> None:
    ev = evidence(letter(), degree())
    err = RuntimeError("x")
    got = statuses(agents(DISCREPANCY=err), ev)
    assert got[A.DISCREPANCY] is S.ERROR
    assert got[A.REVIEW_PRIORITY] is got[A.REPORT] is S.SKIPPED
    got = statuses(agents(IDENTITY=err, EDUCATION=err, EMPLOYMENT=err), ev)
    assert got[A.DISCREPANCY] is S.SKIPPED
    # The report does not need the priority: it can say the priority is unavailable.
    assert statuses(agents(REVIEW_PRIORITY=err), ev)[A.REPORT] is S.COMPLETED


def test_only_runs_the_requested_agents_on_top_of_earlier_results() -> None:
    reg = agents()
    earlier = {A.IDENTITY: AgentResult(S.COMPLETED, "Earlier.")}
    got = statuses(reg, evidence(letter(), degree()), only=downstream(A.EDUCATION),
                   earlier=earlier)  # fmt: skip
    assert set(got) == downstream(A.EDUCATION)
    assert reg[A.DISCREPANCY].seen[0].results[A.IDENTITY].summary == "Earlier."


@pytest.mark.parametrize("label", list(FindingLabel))
def test_every_finding_needs_evidence(label: FindingLabel) -> None:
    with pytest.raises(AgentOutputError):
        finding(label, evidence=())


@pytest.mark.parametrize("label", ["MATCH", "MINOR_VARIATION", "DISCREPANCY"])
def test_a_comparison_needs_two_sources(label: str) -> None:
    with pytest.raises(AgentOutputError):
        finding(FindingLabel(label), evidence=(ref("2020"),))


@pytest.mark.parametrize("bad", [{"confidence": 1.2}, {"explanation": " "}, {"check": ""}])
def test_invalid_findings_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(AgentOutputError):
        finding(**bad)


@pytest.mark.parametrize(
    "text",
    [
        "Employment officially verified.",
        "The degree was verified with the university.",
        "This certificate is fake.",
        "Do not hire this candidate.",
        "The document is genuine.",
    ],
)
def test_forbidden_wording_makes_the_agent_fail(text: str) -> None:
    for result in (
        AgentResult(S.COMPLETED, text),
        AgentResult(S.COMPLETED, "Done.", (finding(explanation=text),)),
        AgentResult(S.COMPLETED, "Done.", output={"notes": [{"text": text}]}),
    ):
        with pytest.raises(AgentOutputError):
            check_result(result)
    reg = agents(IDENTITY=AgentResult(S.COMPLETED, text))
    assert statuses(reg, evidence(letter()))[A.IDENTITY] is S.ERROR


def test_allowed_wording_and_quoted_values() -> None:
    check_result(AgentResult(S.COMPLETED, "Employment evidence is consistent."))
    quoted = finding(
        explanation='The letter states "Verified Systems".',
        evidence=(ref("Verified Systems"), ref("ABC Technologies")),
    )
    check_result(
        AgentResult(
            S.COMPLETED, "Submitted employment evidence contains discrepancies.", (quoted,)
        )
    )
