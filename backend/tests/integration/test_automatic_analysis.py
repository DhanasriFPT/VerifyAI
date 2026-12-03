"""Automatic AI analysis: no click between the candidate's submission and the agents' results.
Synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_agents import by_agent, view
from tests.integration.test_candidate_portal import audit_rows
from tests.integration.test_document_intelligence import staff
from tests.integration.test_human_review import API, post
from tests.integration.test_preliminary_comparison import approve_all, complete, rerun
from verifyai.db.session import set_tenant_context
from verifyai.modules.agents.domain import AgentType as A
from verifyai.modules.agents.service import run_automatic
from verifyai.modules.audit.service import verify_chain

pytestmark = pytest.mark.integration

case_ready = _intelligence.case_ready


@pytest.fixture
def auto(app: Any) -> Any:
    app.state.settings.auto_ai_analysis = True
    yield app
    app.state.settings.auto_ai_analysis = False


def opened(case_ready: Any, make_client: Any) -> tuple[Any, Any, str]:
    ctx = case_ready()
    return ctx, staff(make_client, ctx["tenant"].email("BGV_ANALYST")), ctx["case"]["id"]


def test_submission_to_results_without_a_click(
    auto, case_ready, make_client, owner_engine
) -> None:
    ctx, analyst, cid = opened(case_ready, make_client)
    agents = by_agent(view(analyst, cid))
    assert len(agents) == 7
    for a in agents.values():
        assert a["run"]["status"] == "COMPLETED", a
        assert a["run"]["provisional"] and not a["run"]["outdated"]
    # Real comparisons were made, from values nobody has checked.
    assert agents["DISCREPANCY"]["run"]["findings"]
    # The case itself is untouched: no outcome, no comparison, values still wait for a person.
    case = analyst.get(f"{API}/{cid}").json()
    assert case["status"] == "EXTRACTION_REVIEW" and case.get("preliminary_outcome") is None
    review = analyst.get(f"{API}/{cid}/preliminary-review").json()
    assert review["run"] is None and review["pending_values"] > 0

    rows = [r for r in audit_rows(owner_engine, cid) if r.action == "agent.run"]
    assert len(rows) == 7
    assert all(r.actor_id is None and r.details["requested_by"] == "system" for r in rows)
    assert all(r.details["trigger"] == "AUTO" and r.details["provisional"] for r in rows)
    runs = analyst.get(f"{API}/{cid}/agents/history").json()["runs"]
    assert {(r["operation"], r["requested_by"], r["provisional"]) for r in runs} == {
        ("AUTO", None, True)
    }

    # Checking the values marks the results as outdated; completing the check runs them again.
    approve_all(analyst, cid)
    assert by_agent(view(analyst, cid))["DISCREPANCY"]["run"]["outdated"]
    assert complete(analyst, cid).status_code == 200
    final = by_agent(view(analyst, cid))
    for a in final.values():
        assert a["run"]["analysis_no"] == 2
        assert not a["run"]["provisional"] and not a["run"]["outdated"]
    assert any(f["discrepancy_id"] for f in final["DISCREPANCY"]["run"]["findings"])
    assert rerun(analyst, cid).status_code == 200
    assert by_agent(view(analyst, cid))["REPORT"]["run"]["analysis_no"] == 3
    with Session(owner_engine) as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert verify_chain(db).valid


def test_unchanged_information_is_not_analysed_twice(auto, case_ready, make_client) -> None:
    ctx, analyst, cid = opened(case_ready, make_client)
    with auto.state.sessionmaker() as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert run_automatic(db, cid, auto.state.agent_registry) is False
        db.commit()
    assert by_agent(view(analyst, cid))["DOCUMENT"]["run"]["analysis_no"] == 1


def test_nothing_runs_without_consent(auto, case_ready, make_client) -> None:
    auto.state.settings.auto_ai_analysis = False
    ctx, analyst, cid = opened(case_ready, make_client)
    auto.state.settings.auto_ai_analysis = True
    assert ctx["portal"].post("/consent/withdraw").status_code == 200
    with auto.state.sessionmaker() as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert run_automatic(db, cid, auto.state.agent_registry) is False
    assert all(a["run"] is None for a in view(analyst, cid)["agents"])


def test_failures_never_stop_the_case(auto, case_ready, make_client, monkeypatch) -> None:
    import verifyai.modules.agents.service as svc

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic")

    with monkeypatch.context() as m:
        m.setattr(svc, "_input", broken)
        _ctx, analyst, cid = opened(case_ready, make_client)
        assert analyst.get(f"{API}/{cid}").json()["status"] == "EXTRACTION_REVIEW"
        approve_all(analyst, cid)
        assert complete(analyst, cid).status_code == 200
    assert analyst.get(f"{API}/{cid}").json()["status"] == "PRELIMINARY_REVIEW"
    assert all(a["run"] is None for a in view(analyst, cid)["agents"])
    r = post(analyst, f"/{cid}/agents/run")  # the button is the fallback
    assert r.status_code == 200 and not by_agent(r.json())["REPORT"]["run"]["provisional"]


def test_early_results_stay_out_of_the_report(auto, case_ready, make_client) -> None:
    _ctx, analyst, cid = opened(case_ready, make_client)
    auto.state.settings.auto_ai_analysis = False
    approve_all(analyst, cid)
    assert complete(analyst, cid).status_code == 200
    r = post(analyst, f"/{cid}/report")
    assert r.status_code == 201, r.text
    assert not r.json()["report"]["content"].get("ai_analysis")


def test_one_failed_agent_can_be_retried_early(auto, case_ready, make_client) -> None:
    from tests.unit.test_agent_framework import FakeAgent

    working = auto.state.agent_registry
    auto.state.agent_registry = {**working, A.EDUCATION: FakeAgent(A.EDUCATION, RuntimeError("x"))}
    _ctx, analyst, cid = opened(case_ready, make_client)
    auto.state.agent_registry = working
    first = by_agent(view(analyst, cid))
    assert first["EDUCATION"]["run"]["status"] == "ERROR" and first["EDUCATION"]["can_retry"]
    r = post(analyst, f"/{cid}/agents/EDUCATION/retry")
    assert r.status_code == 200, r.text
    assert by_agent(r.json())["EDUCATION"]["run"]["status"] == "COMPLETED"
    assert by_agent(r.json())["EDUCATION"]["run"]["provisional"]


# --- automatic draft report ----------------------------------------------------------------


@pytest.fixture
def full(auto: Any) -> Any:
    auto.state.settings.auto_draft_report = True
    yield auto
    auto.state.settings.auto_draft_report = False


def report_of(client: Any, cid: str) -> Any:
    return client.get(f"{API}/{cid}/report").json()["report"]


def test_submission_to_draft_report_without_a_click(
    full, case_ready, make_client, owner_engine
) -> None:
    ctx, analyst, cid = opened(case_ready, make_client)
    assert analyst.get(f"{API}/{cid}").json()["status"] == "PRELIMINARY_REVIEW"
    agents = by_agent(view(analyst, cid))
    assert all(not a["run"]["provisional"] and not a["run"]["outdated"] for a in agents.values())
    assert view(analyst, cid)["values_unchecked"] is True

    rep = report_of(analyst, cid)
    assert rep["status"] == "DRAFT" and rep["generated_by_name"] is None and rep["is_current"]
    auto = rep["content"]["automatic_review"]
    assert auto["accepted"] > 0 and "not individually checked by a person" in auto["notice"]
    assert rep["content"]["ai_analysis"]["available"]
    assert "All decisions in this report were made by people" not in rep["content"]["ai_disclosure"]

    # HR cannot see it, and nothing is recorded as if a person had done it.
    assert report_of(ctx["hr"], cid) is None
    rows = audit_rows(owner_engine, cid)
    for action in ("fields.accepted_automatically", "comparison.completed", "report.generated"):
        row = next(r for r in rows if r.action == action)
        assert row.actor_id is None and row.actor_type == "SYSTEM"
    assert not [r for r in rows if r.action in ("field.reviewed", "report.approved")]
    with Session(owner_engine) as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert verify_chain(db).valid
        assert db.execute(
            text("SELECT count(*) FROM field_reviews WHERE case_id = :c"), {"c": cid}
        ).scalar() == 0  # fmt: skip


def test_correction_compares_again_and_drafts_a_new_report(
    full, case_ready, make_client
) -> None:
    _ctx, analyst, cid = opened(case_ready, make_client)
    detail = _intelligence.analysis_of(analyst, cid, "DEGREE_CERTIFICATE")
    assert detail["can_review"]
    f = next(x for x in detail["fields"] if x["field_name"] == "university")
    assert f["review_status"] == "AUTO_ACCEPTED"
    codes = {d["code"] for d in analyst.get(f"{API}/{cid}/preliminary-review").json()["run"]
             ["discrepancies"]}  # fmt: skip
    assert "INSTITUTION_MISMATCH" in codes
    r = _intelligence.review(
        analyst, cid, f, action="EDIT", value="Example University",
        reason="Synthetic correction from the original",
    )  # fmt: skip
    assert r.status_code == 200, r.text
    after = analyst.get(f"{API}/{cid}/preliminary-review").json()
    assert "INSTITUTION_MISMATCH" not in {d["code"] for d in after["run"]["discrepancies"]}
    rep = report_of(analyst, cid)
    assert rep["version_no"] == 2 and rep["is_current"]
    assert not by_agent(view(analyst, cid))["REPORT"]["run"]["outdated"]


def test_a_person_approves_and_decisions_close_corrections(
    full, case_ready, make_client
) -> None:
    ctx, analyst, cid = opened(case_ready, make_client)
    rep = report_of(analyst, cid)
    assert rep["can_approve"] is False  # a finding still needs a decision
    from tests.integration.test_human_review import resolve, workspace

    for d in workspace(analyst, cid)["run"]["discrepancies"]:
        assert resolve(analyst, cid, d["id"], "NO_MATERIAL_DIFFERENCE").status_code in (200, 201)
    assert not _intelligence.analysis_of(analyst, cid, "DEGREE_CERTIFICATE")["can_review"]
    rep = post(analyst, f"/{cid}/report").json()["report"]
    assert rep["can_approve"] is True
    assert report_of(ctx["hr"], cid) is None


def test_unclear_values_are_left_out(full, case_ready, make_client, monkeypatch) -> None:
    import verifyai.modules.discrepancies.automatic as m

    monkeypatch.setattr(
        m, "clearly_read", lambda _a, f: f.field_name not in ("university", "dateOfBirth")
    )
    _ctx, analyst, cid = opened(case_ready, make_client)
    rep = report_of(analyst, cid)
    assert {u["field"] for u in rep["content"]["automatic_review"]["unclear"]} >= {"University"}
    detail = _intelligence.analysis_of(analyst, cid, "DEGREE_CERTIFICATE")
    f = next(x for x in detail["fields"] if x["field_name"] == "university")
    assert f["review_status"] == "AUTO_EXCLUDED" and f["value"]
    run = analyst.get(f"{API}/{cid}/preliminary-review").json()["run"]
    assert "Example State University" not in str(run)


def test_draft_failure_keeps_the_comparison(full, case_ready, make_client, monkeypatch) -> None:
    import verifyai.modules.discrepancies.automatic as m

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic")

    monkeypatch.setattr(m.report, "draft", broken)
    _ctx, analyst, cid = opened(case_ready, make_client)
    assert analyst.get(f"{API}/{cid}").json()["status"] == "PRELIMINARY_REVIEW"
    assert report_of(analyst, cid) is None


def test_comparison_failure_keeps_extraction_review(
    full, case_ready, make_client, monkeypatch
) -> None:
    import verifyai.modules.discrepancies.automatic as m

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic")

    monkeypatch.setattr(m, "_run", broken)
    _ctx, analyst, cid = opened(case_ready, make_client)
    assert analyst.get(f"{API}/{cid}").json()["status"] == "EXTRACTION_REVIEW"
    assert by_agent(view(analyst, cid))["DISCREPANCY"]["run"]["provisional"]


def test_waiting_case_continues_and_keeps_human_decisions(
    auto, case_ready, make_client
) -> None:
    from verifyai.modules.discrepancies.automatic import process

    ctx, analyst, cid = opened(case_ready, make_client)
    f = next(
        x for x in _intelligence.analysis_of(analyst, cid, "EXPERIENCE_LETTER")["fields"]
        if x["value"]
    )  # fmt: skip
    assert _intelligence.review(analyst, cid, f, action="APPROVE").status_code == 200

    def run() -> bool:
        with auto.state.sessionmaker() as db:
            set_tenant_context(db, ctx["tenant"].org_id, None)
            out: bool = process(db, cid, auto.state.agent_registry)
            db.commit()
            return out

    assert run() is True
    fields = _intelligence.analysis_of(analyst, cid, "EXPERIENCE_LETTER")["fields"]
    assert next(x for x in fields if x["id"] == f["id"])["review_status"] == "APPROVED"
    assert report_of(analyst, cid)["version_no"] == 1


def test_no_consent_no_automatic_review(auto, case_ready, make_client) -> None:
    from verifyai.modules.discrepancies.automatic import process

    ctx, analyst, cid = opened(case_ready, make_client)
    ctx["portal"].post("/consent/withdraw")
    with auto.state.sessionmaker() as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert process(db, cid, auto.state.agent_registry) is False
        db.commit()
    assert report_of(analyst, cid) is None
