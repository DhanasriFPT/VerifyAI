"""Agent API end to end with stand-in agents: storing, retry, permissions, consent, isolation,
audit. Synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_candidate_portal import audit_rows, sql_fails
from tests.integration.test_document_intelligence import staff
from tests.integration.test_human_review import API, compared, post, resolve, workspace
from tests.integration.test_preliminary_comparison import approve_all, complete
from tests.unit.test_agent_framework import FakeAgent, finding, ref
from verifyai.db.session import set_tenant_context
from verifyai.modules.agents.base import AgentResult
from verifyai.modules.agents.domain import AgentStatus, AgentType
from verifyai.modules.agents.domain import AgentType as A
from verifyai.modules.agents.schemas import ANALYSIS_NOTICE
from verifyai.modules.audit.service import verify_chain

pytestmark = pytest.mark.integration

case_ready = _intelligence.case_ready  # shared fixture: a submitted, analysed case

SECRET = "Synthetic private value"


def install(app: Any, **outcomes: Any) -> dict[AgentType, FakeAgent]:
    reg = {a: FakeAgent(a, outcomes.get(a.value)) for a in A}
    app.state.agent_registry = reg
    return reg


def with_finding() -> AgentResult:
    return AgentResult(
        AgentStatus.COMPLETED,
        "One difference.",
        (finding(evidence=(ref(SECRET), ref("2020")), confidence=0.9),),
        {"checks": 1},
    )


def view(client: Any, cid: str) -> dict[str, Any]:
    r = client.get(f"{API}/{cid}/agents")
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def by_agent(data: dict[str, Any]) -> dict[str, Any]:
    return {a["agent"]: a for a in data["agents"]}


def test_without_installed_agents(case_ready, make_client, app) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    app.state.agent_registry = {}
    data = view(analyst, cid)
    assert data["notice"] == ANALYSIS_NOTICE and data["can_run"] is False
    assert [a["agent"] for a in data["agents"]] == [a.value for a in A]
    assert all(a["run"] is None and a["available"] is False for a in data["agents"])
    assert post(analyst, f"/{cid}/agents/run").status_code == 409


def test_run_stores_results_and_changes_nothing_else(
    case_ready, make_client, app, owner_engine
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    before, case_before = workspace(analyst, cid), analyst.get(f"{API}/{cid}").json()
    install(app, EDUCATION=with_finding())
    assert view(analyst, cid)["can_run"] is True

    r = post(analyst, f"/{cid}/agents/run")
    assert r.status_code == 200, r.text
    agents = by_agent(r.json())
    assert {a["run"]["status"] for a in agents.values()} == {"COMPLETED"}
    assert all(a["run"]["outdated"] is False for a in agents.values())
    f = agents["EDUCATION"]["run"]["findings"][0]
    assert (f["check"], f["label"], f["confidence"]) == ("GRADUATION_YEAR", "DISCREPANCY", 0.9)
    assert [e["value"] for e in f["evidence"]] == [SECRET, "2020"]
    assert by_agent(view(analyst, cid)) == agents  # the same when read again

    # A second analysis is kept beside the first one.
    again = by_agent(post(analyst, f"/{cid}/agents/run").json())
    assert again["EDUCATION"]["run"]["analysis_no"] == 2

    after, case_after = workspace(analyst, cid), analyst.get(f"{API}/{cid}").json()
    assert after["run"] == before["run"] and after["review"] == before["review"]
    assert case_after["status"] == case_before["status"]
    assert case_after["preliminary_outcome"] == case_before["preliminary_outcome"]

    rows = [a for a in audit_rows(owner_engine, cid) if a.action == "agent.run"]
    assert len(rows) == 14 and {a.actor_type for a in rows} == {"AI"}
    edu = next(a for a in rows if a.details["agent"] == "EDUCATION")
    assert edu.details["findings"] == {"DISCREPANCY": 1}
    assert edu.details["agent_version"] == "test-v1"
    assert SECRET not in str([a.details for a in rows])


def test_failed_agent_can_be_retried_alone(case_ready, make_client, app, owner_engine) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    install(app, IDENTITY=with_finding(), EDUCATION=RuntimeError(SECRET))
    agents = by_agent(post(analyst, f"/{cid}/agents/run").json())
    assert agents["EDUCATION"]["run"]["status"] == "ERROR"
    assert agents["EDUCATION"]["can_retry"] is True
    assert agents["EMPLOYMENT"]["run"]["status"] == "COMPLETED"
    assert agents["EMPLOYMENT"]["can_retry"] is False
    assert analyst.get(f"{API}/{cid}").json()["status"] == "PRELIMINARY_REVIEW"
    assert post(analyst, f"/{cid}/agents/EMPLOYMENT/retry").status_code == 409
    assert post(analyst, f"/{cid}/agents/UNKNOWN/retry").status_code == 422

    reg = install(app)
    r = post(analyst, f"/{cid}/agents/EDUCATION/retry")
    assert r.status_code == 200, r.text
    agents = by_agent(r.json())
    nos = {k: a["run"]["analysis_no"] for k, a in agents.items()}
    assert nos == {"DOCUMENT": 1, "IDENTITY": 1, "EMPLOYMENT": 1, "EDUCATION": 2,
                   "DISCREPANCY": 2, "REVIEW_PRIORITY": 2, "REPORT": 2}  # fmt: skip
    assert {a["run"]["status"] for a in agents.values()} == {"COMPLETED"}
    # The later agents received the stored results of the agents that were not run again.
    stored = reg[A.DISCREPANCY].seen[0].results[A.IDENTITY]
    assert stored.findings == with_finding().findings
    assert post(analyst, f"/{cid}/agents/EDUCATION/retry").status_code == 409

    rows = [a for a in audit_rows(owner_engine, cid) if a.action == "agent.run"]
    failed = [a for a in rows if a.outcome == "FAILURE"]
    assert len(failed) == 1 and failed[0].details["error"] == "RuntimeError"
    assert SECRET not in str([a.details for a in rows])


def test_result_that_cannot_be_saved_does_not_lose_the_others(
    case_ready, make_client, app
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    unstorable = finding(evidence=(ref("a" + chr(0)), ref("b")))  # PostgreSQL refuses NUL
    install(app, EMPLOYMENT=AgentResult(AgentStatus.COMPLETED, "Done.", (unstorable,)))
    agents = by_agent(post(analyst, f"/{cid}/agents/run").json())
    assert agents["EMPLOYMENT"]["run"]["status"] == "ERROR"
    assert agents["IDENTITY"]["run"]["status"] == "COMPLETED"


def test_before_extraction_review_only_the_document_agent_runs(
    case_ready, make_client, app
) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    install(app)
    agents = by_agent(post(analyst, f"/{cid}/agents/run").json())
    assert agents["DOCUMENT"]["run"]["status"] == "COMPLETED"
    others = [a for k, a in agents.items() if k != "DOCUMENT"]
    assert all(a["run"] is None and a["decision"] == "WAITING_FOR_REVIEW" for a in others)


def test_permissions_and_tenant_isolation(
    case_ready, make_client, make_tenant, app, owner_engine
) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    install(app)
    t = ctx["tenant"]
    assert ctx["hr"].get(f"{API}/{cid}/agents").status_code == 403
    assert post(ctx["hr"], f"/{cid}/agents/run").status_code == 403
    auditor = staff(make_client, t.email("AUDITOR"))
    assert view(auditor, cid)["can_run"] is False
    assert post(auditor, f"/{cid}/agents/run").status_code == 403
    unassigned = staff(make_client, ctx["other_analyst"])
    assert view(unassigned, cid)["can_run"] is False
    assert post(unassigned, f"/{cid}/agents/run").status_code == 403
    assert post(unassigned, f"/{cid}/agents/REPORT/retry").status_code == 403
    denied = [a for a in audit_rows(owner_engine, cid) if a.action == "authz.permission_denied"]
    assert denied[-1].details["attempted"] == "retry_agent"
    outsider = staff(make_client, make_tenant(("ADMIN",)).email("ADMIN"))
    assert outsider.get(f"{API}/{cid}/agents").status_code == 404
    assert post(outsider, f"/{cid}/agents/run").status_code == 404
    assert make_client().get(f"{API}/{cid}/agents").status_code == 401
    admin = staff(make_client, t.email("ADMIN"))
    assert post(admin, f"/{cid}/agents/run").status_code == 200
    assert analyst.post(f"{API}/{cid}/agents/run").status_code == 403  # no CSRF token


def test_needs_active_consent(case_ready, make_client, app, owner_engine) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    install(app)
    r = ctx["portal"].post("/consent/withdraw")
    assert r.status_code == 200, r.text
    assert view(analyst, cid)["can_run"] is False
    assert post(analyst, f"/{cid}/agents/run").status_code in (403, 409)
    assert not [a for a in audit_rows(owner_engine, cid) if a.action == "agent.run"]


def test_records_are_write_once(case_ready, make_client, app, app_engine, owner_engine) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    install(app, EDUCATION=with_finding())
    post(analyst, f"/{cid}/agents/run")
    org = ctx["tenant"].org_id
    for table in ("ai_agent_runs", "ai_agent_findings", "ai_agent_evidence"):
        with owner_engine.connect() as c:
            n = c.execute(text(f"SELECT count(*) FROM {table} WHERE case_id = :c"), {"c": cid})
            assert n.scalar_one() > 0
        for sql in (f"UPDATE {table} SET created_at = now() WHERE case_id = :c",
                    f"DELETE FROM {table} WHERE case_id = :c"):  # fmt: skip
            sql_fails(app_engine, "permission denied", sql, {"c": cid}, org)
            sql_fails(owner_engine, "write-once|write_once|cannot|immutable", sql, {"c": cid})


def test_document_agent_reports_the_real_document_readings(
    case_ready, make_client, app, owner_engine
) -> None:
    from verifyai.modules.agents.document import DocumentAgent

    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    # The agent is installed by default.
    assert isinstance(app.state.agent_registry[A.DOCUMENT], DocumentAgent)
    before = analyst.get(f"{API}/{cid}/intelligence").json()

    r = post(analyst, f"/{cid}/agents/run")
    assert r.status_code == 200, r.text
    agent = by_agent(r.json())["DOCUMENT"]["run"]
    assert agent["status"] == "COMPLETED" and agent["agent_version"] == "document-agent-v1"
    assert agent["model"].startswith("mock:")
    docs = {d["document_type"]: d for d in agent["output"]["documents"]}
    assert set(docs) == {"EXPERIENCE_LETTER", "IDENTITY_DOCUMENT", "DEGREE_CERTIFICATE"}
    letter = docs["EXPERIENCE_LETTER"]
    assert letter["fields"]["employee_name"] == "Synthetic Candidate"
    assert letter["fields"]["start_date"] == "2019-07-01"
    assert letter["fields"]["end_date"] == "2023-06-30"
    assert 0 < letter["confidence"]["designation"] <= 1
    assert docs["DEGREE_CERTIFICATE"]["fields"]["graduation_year"] == "2019"
    # The identity number is masked, and no raw OCR text is included.
    assert "ABCDE1234F" not in r.text and "Permanent Account Number Card" not in r.text
    assert letter["review"]["designation"] == "PENDING"

    # Reading again never changes what the analyst reviews.
    assert analyst.get(f"{API}/{cid}/intelligence").json() == before
    run = next(a for a in audit_rows(owner_engine, cid) if a.action == "agent.run")
    assert run.details["model"].startswith("mock:")
    assert "Synthetic Candidate" not in str(run.details)


def test_document_agent_with_an_unreadable_document(case_ready, make_client) -> None:
    from tests import files

    ok = _intelligence.DOCS
    uploads = {k: (v, f"{k.lower()}.pdf", "application/pdf") for k, v in ok.items()}
    uploads["DEGREE_CERTIFICATE"] = (files.text_pdf([[]]), "blank.pdf", "application/pdf")
    ctx = case_ready(docs=uploads)
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["DOCUMENT"]["run"]
    assert run["status"] == "COMPLETED"
    assert run["output"]["counts"]["readable"] == 2
    blank = next(d for d in run["output"]["documents"] if not d["readable"])
    assert blank["submitted_as"] == "DEGREE_CERTIFICATE"
    assert not any(blank["fields"].values()) and blank["warnings"]
    assert [f["check"] for f in run["findings"]] == ["DOCUMENT_READABILITY"]


def test_identity_agent_on_a_real_case(case_ready, make_client, owner_engine) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    # Before the analyst has checked the extracted values, nothing is compared.
    agents = by_agent(post(analyst, f"/{cid}/agents/run").json())
    assert agents["IDENTITY"]["run"] is None
    approve_all(analyst, cid, {("DEGREE_CERTIFICATE", "candidateName"): "Synthetic C Candidate"})
    assert complete(analyst, cid).status_code == 200

    r = post(analyst, f"/{cid}/agents/run")
    run = by_agent(r.json())["IDENTITY"]["run"]
    assert (run["status"], run["agent_version"]) == ("COMPLETED", "identity-agent-v1")
    checks = {c["check"]: c for c in run["output"]["checks"]}
    assert checks["NAME"]["status"] == "VARIATION_DETECTED"
    assert checks["DATE_OF_BIRTH"]["status"] == "MATCH"
    f = next(f for f in run["findings"] if f["label"] == "MINOR_VARIATION")
    # The value the analyst corrected is the one compared, and it can be traced to its document.
    assert [e["value"] for e in f["evidence"]] == ["Synthetic Candidate", "Synthetic C Candidate"]
    assert f["evidence"][1]["reference"]["document_id"]
    # The Findings tab says the same.
    codes = {d["code"] for d in workspace(analyst, cid)["run"]["discrepancies"]}
    assert "NAME_VARIATION" in codes
    rows = [a for a in audit_rows(owner_engine, cid) if a.action == "agent.run"]
    assert "Synthetic" not in str([a.details for a in rows])


def test_education_agent_on_a_real_case(case_ready, make_client) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, {("DEGREE_CERTIFICATE", "graduationYear"): "2018"})
    assert complete(analyst, cid).status_code == 200
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["EDUCATION"]["run"]
    assert (run["status"], run["agent_version"]) == ("COMPLETED", "education-agent-v1")
    assert run["summary"] == "Submitted education evidence contains discrepancies."
    checks = {c["check"]: c for c in run["output"]["checks"]}
    year = checks["GRADUATION_YEAR"]
    assert (year["candidate_value"], year["evidence_value"]) == ("2019", "2018")
    assert checks["DEGREE"]["status"] == "MATCH"
    codes = {d["code"] for d in workspace(analyst, cid)["run"]["discrepancies"]}
    assert "GRADUATION_YEAR_MISMATCH" in codes


def test_employment_agent_on_a_real_case(case_ready, make_client) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, {("EXPERIENCE_LETTER", "endDate"): "31-12-2022"})
    assert complete(analyst, cid).status_code == 200
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["EMPLOYMENT"]["run"]
    assert (run["status"], run["agent_version"]) == ("COMPLETED", "employment-agent-v1")
    assert run["summary"] == "Submitted employment evidence contains discrepancies."
    checks = {c["check"]: c for c in run["output"]["checks"]}
    assert checks["END_DATE"]["status"] == "DISCREPANCY"
    assert checks["EMPLOYMENT_DURATION"]["status"] == "DISCREPANCY"
    assert checks["EMPLOYER"]["status"] == checks["START_DATE"]["status"] == "MATCH"
    codes = {d["code"] for d in workspace(analyst, cid)["run"]["discrepancies"]}
    assert "EMPLOYMENT_END_DATE_MISMATCH" in codes


def test_discrepancy_agent_links_to_the_findings_people_review(case_ready, make_client) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["DISCREPANCY"]["run"]
    assert (run["status"], run["agent_version"]) == ("COMPLETED", "discrepancy-agent-v1")
    reviewed = {d["id"]: d["explanation"] for d in workspace(analyst, cid)["run"]["discrepancies"]}
    linked = {f["discrepancy_id"]: f["explanation"] for f in run["findings"]}
    assert linked == reviewed and len(reviewed) >= 2
    for e in run["output"]["findings"]:
        if e["classification"] == "DISCREPANCY":
            assert e["source_a"] and e["value_a"] and e["source_b"] and e["value_b"]

    # A new comparison makes the analysis out of date; running it again links to the new rows.
    assert post(analyst, f"/{cid}/preliminary-review/run").status_code == 200
    assert by_agent(view(analyst, cid))["DISCREPANCY"]["run"]["outdated"] is True
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["DISCREPANCY"]["run"]
    new = {d["id"] for d in workspace(analyst, cid)["run"]["discrepancies"]}
    assert {f["discrepancy_id"] for f in run["findings"]} == new
    assert not new & set(reviewed)


def test_review_priority_on_a_real_case_changes_no_outcome(case_ready, make_client) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    before = analyst.get(f"{API}/{cid}").json()
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["REVIEW_PRIORITY"]["run"]
    assert (run["status"], run["agent_version"]) == ("COMPLETED", "review-priority-agent-v1")
    # One important difference (institution) and one smaller one (designation).
    assert run["output"]["review_priority"] == "MEDIUM_REVIEW_PRIORITY"
    assert len(run["output"]["reasons"]) == 2 and run["findings"] == []
    after = analyst.get(f"{API}/{cid}").json()
    assert (after["status"], after["preliminary_outcome"]) == (
        before["status"],
        before["preliminary_outcome"],
    )


def test_report_contains_the_agents_part_only_after_they_ran(case_ready, make_client) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    first = post(analyst, f"/{cid}/report").json()["report"]
    assert "ai_analysis" not in first["content"] and first["is_current"] is True

    agents = by_agent(post(analyst, f"/{cid}/agents/run").json())
    assert {a["run"]["status"] for a in agents.values()} == {"COMPLETED"}
    # The earlier draft no longer shows everything: a new version is needed.
    assert analyst.get(f"{API}/{cid}/report").json()["report"]["is_current"] is False
    rep = post(analyst, f"/{cid}/report").json()["report"]
    part = rep["content"]["ai_analysis"]
    assert part["available"] is True and part["current"] is True and rep["is_current"] is True
    assert part["sections"]["notice"] == ANALYSIS_NOTICE
    assert part["human_review"]["status"] == "AWAITING_DECISIONS"
    assert part["human_review"]["awaiting"] == len(workspace(analyst, cid)["run"]["discrepancies"])
    assert len(part["sections"]["discrepancies"]) == 2
    assert "ABCDE1234F" not in str(part)

    # The existing workflow is unchanged: decide every finding, then approve.
    for d in workspace(analyst, cid)["run"]["discrepancies"]:
        assert resolve(analyst, cid, d["id"], "NO_MATERIAL_DIFFERENCE").status_code == 200
    rep = post(analyst, f"/{cid}/report").json()["report"]
    assert rep["content"]["ai_analysis"]["human_review"]["status"] == "DECISIONS_RECORDED"
    body = {"content_sha256": rep["content_sha256"], "confirm": True}
    r = post(analyst, f"/{cid}/report/{rep['id']}/approve", body)
    assert r.status_code == 200, r.text
    hr = ctx["hr"].get(f"{API}/{cid}/report").json()["report"]
    assert hr["status"] == "APPROVED" and hr["content"]["ai_analysis"]["available"] is True


def test_human_decision_on_an_agent_finding(case_ready, make_client, owner_engine) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["DISCREPANCY"]["run"]
    finding_ = next(f for f in run["findings"] if f["check"] == "DESIGNATION")
    did = finding_["discrepancy_id"]
    r = resolve(analyst, cid, did, "NO_MATERIAL_DIFFERENCE")
    assert r.status_code == 200 and r.json()["state"] == "RESOLVED"
    # The decision belongs to the person: the agent's finding stays exactly as it was reported.
    again = by_agent(view(analyst, cid))["DISCREPANCY"]["run"]
    assert again["findings"] == run["findings"] and again["outdated"] is False
    row = next(a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.resolved")
    assert row.actor_type == "USER" and row.details["finding_decision"] == "CLEARED"


def test_history_links_runs_to_human_decisions(
    case_ready, make_client, make_tenant, owner_engine
) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    assert analyst.get(f"{API}/{cid}/agents/history").json() == {"runs": [], "human": []}
    run = by_agent(post(analyst, f"/{cid}/agents/run").json())["DISCREPANCY"]["run"]
    ids = {f["check"]: f["discrepancy_id"] for f in run["findings"]}
    reason = "Checked against the original letter."
    assert resolve(
        analyst, cid, ids["DESIGNATION"], "NO_MATERIAL_DIFFERENCE", note=reason
    ).status_code == 200
    other = next(v for k, v in ids.items() if k != "DESIGNATION")
    assert resolve(
        analyst, cid, other, "REQUIRES_AUTHORITATIVE_VERIFICATION"
    ).status_code == 200
    note = {"kind": "COMMENT", "note": "Asked HR about the university name."}
    assert post(analyst, f"/{cid}/discrepancies/{other}/notes", note).status_code == 201

    r = analyst.get(f"{API}/{cid}/agents/history")
    assert r.status_code == 200, r.text
    h = r.json()
    assert len(h["runs"]) == 7 and all(x["requested_by"] for x in h["runs"])
    education = next(x for x in h["runs"] if x["agent"] == "EDUCATION")
    assert education["evidence"] and education["agent_version"] == "education-agent-v1"
    assert education["operation"] == "RUN" and education["input_digest"]
    decisions = {x["check"]: x for x in h["human"] if x["action"] == "DECISION"}
    mine = decisions["DESIGNATION"]
    assert (mine["override"], mine["decision"], mine["reason"]) == (True, "CLEARED", reason)
    assert mine["reviewer"] and mine["analysis_no"] == 1
    assert [x["override"] for k, x in decisions.items() if k != "DESIGNATION"] == [False]
    assert [x["action"] for x in h["human"]].count("COMMENT") == 1

    # The tamper-evident audit log links them too, with ids and codes only.
    rows = [a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.resolved"]
    override = next(a for a in rows if a.details["agent_override"])
    assert override.details["agents"] == ["DISCREPANCY", "EMPLOYMENT"]
    assert len(override.details["agent_findings"]) == 2
    assert reason not in str(override.details)
    commented = next(
        a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.commented"
    )
    assert "DISCREPANCY" in commented.details["agents"]
    with Session(owner_engine) as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert verify_chain(db).valid

    # Viewing the analysis is audited but does not fill the case timeline.
    actions = [a["action"] for a in analyst.get(f"{API}/{cid}/activity").json()]
    assert "agent.run" in actions and "agent.analysis_viewed" not in actions
    assert ctx["hr"].get(f"{API}/{cid}/agents/history").status_code == 403
    outsider = staff(make_client, make_tenant(("ADMIN",)).email("ADMIN"))
    assert outsider.get(f"{API}/{cid}/agents/history").status_code == 404


def test_decisions_without_agents_are_audited_as_before(
    case_ready, make_client, owner_engine
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    did = workspace(analyst, cid)["run"]["discrepancies"][0]["id"]
    assert resolve(analyst, cid, did, "NO_MATERIAL_DIFFERENCE").status_code == 200
    row = next(a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.resolved")
    assert "agents" not in row.details and "agent_override" not in row.details
