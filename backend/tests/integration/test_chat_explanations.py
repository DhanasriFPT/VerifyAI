"""VerifyAI Assistant, case evidence: summaries, differences, comparison, corrections and audit
history, per role; and the optional model in the middle of it. Synthetic demo scenario."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tests.conftest import TEST_PASSWORD, login
from tests.integration.test_candidate_portal import accepted, audit_rows, invited
from tests.integration.test_cases import post
from tests.integration.test_chat import API, ask, c_say, c_start, start
from tests.unit.test_chat_explaining import Fake
from verifyai.ai.base import AIError
from verifyai.ai.gateway import AIGateway
from verifyai.demo.scenarios import SCENARIOS, run_scenario
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.chat.evidence import NOT_PERMITTED
from verifyai.modules.chat.models import ChatMessage
from verifyai.modules.chat.service import NO_CONSENT, NOT_ENOUGH

pytestmark = pytest.mark.integration
__all__ = ["invited"]  # shared fixture


@pytest.fixture
def case(app: FastAPI, make_tenant: Any, make_client: Any) -> Any:
    """Demo candidate B (differences in designation and dates): (case id, client per role)."""
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    r = run_scenario(app, SCENARIOS[1], TEST_PASSWORD, hr_email=t.email("HR_RECRUITER"),
                     analyst_email=t.email("BGV_ANALYST"))  # fmt: skip

    def client(role: str) -> Any:
        return login(make_client(), t.email(role))

    return r.case_id, client


def approve_report(analyst: Any, cid: str) -> None:
    run = analyst.get(f"/api/v1/cases/{cid}/preliminary-review").json()["run"]
    for d in run["discrepancies"]:
        r = post(analyst, f"/api/v1/cases/{cid}/discrepancies/{d['id']}/resolutions",
                 {"resolution": "REQUIRES_AUTHORITATIVE_VERIFICATION", "expected_version": 0,
                  "note": "Internal analyst note about this item."})  # fmt: skip
        assert r.status_code == 200, r.text
    rep = post(analyst, f"/api/v1/cases/{cid}/report").json()["report"]
    r = post(analyst, f"/api/v1/cases/{cid}/report/{rep['id']}/approve",
             {"content_sha256": rep["content_sha256"], "confirm": True})  # fmt: skip
    assert r.status_code == 200, r.text


def cited(answer: Any) -> None:
    reply = answer["reply"]
    sources = {(c["source_type"], c["source_id"]) for c in reply["citations"]}
    assert sources
    for x in [*reply["facts"], *reply["discrepancies"]]:
        assert (x["source_type"], x["source_id"]) in sources


def test_analyst_questions(case: Any) -> None:
    cid, client = case
    analyst = client("BGV_ANALYST")
    a = ask(analyst, cid, "Show unresolved discrepancies.")
    assert a["type"] == "ANSWER"
    cited(a)
    titles = {d["field"] for d in a["reply"]["discrepancies"]}
    assert {"Designation differs", "Employment start date differs"} <= titles
    d = next(d for d in a["reply"]["discrepancies"] if d["field"] == "Designation differs")
    assert (d["entered_value"], d["requires_human_review"]) == ("Senior QA Engineer", True)
    assert "QA Engineer" in d["evidence_value"]
    assert a["reply"]["suggested_actions"][0]["link"] == f"/cases/{cid}?tab=discrepancies"
    assert a["reply"]["generated_by"] == "RULES"

    a = ask(analyst, cid, "Summarize the extracted evidence.")
    cited(a)
    assert {c["source_type"] for c in a["reply"]["citations"]} == {"DOCUMENT"}
    a = ask(analyst, cid, "Compare entered and extracted employment information.")
    cited(a)
    facts = [f["text"] for f in a["reply"]["facts"]]
    assert any("Senior QA Engineer" in f and "requires manual review" in f for f in facts)
    a = ask(analyst, cid, "Suggest manual-review steps.")
    assert any("relieving letters" in x["label"] for x in a["reply"]["suggested_actions"])
    # The full UAN never appears.
    for q in ("Summarize the extracted evidence.", "Explain the discrepancies."):
        assert "100200301234" not in str(ask(analyst, cid, q))


def test_hr_sees_only_the_approved_report(case: Any) -> None:
    cid, client = case
    hr, analyst = client("HR_RECRUITER"), client("BGV_ANALYST")
    for q in ("Summarize the report.", "Explain the discrepancies."):
        a = ask(hr, cid, q)
        assert (a["type"], a["content"]) == ("NO_EVIDENCE", NOT_ENOUGH)
    for q in ("Summarize the extracted evidence.", "Compare entered and extracted information.",
              "Show the case audit history.", "Why was this document rejected?"):  # fmt: skip
        a = ask(hr, cid, q)
        assert (a["type"], a["content"]) == ("REFUSAL", NOT_PERMITTED)
    assert ask(analyst, cid, "Summarize the report.")["type"] in ("NO_EVIDENCE", "ANSWER")

    approve_report(analyst, cid)
    a = ask(hr, cid, "Summarize the report.")
    cited(a)
    assert "approved by a person" in a["reply"]["facts"][0]["text"]
    a = ask(hr, cid, "Explain the employment discrepancies.")
    cited(a)
    assert any(d["field"] == "Designation differs" for d in a["reply"]["discrepancies"])
    assert all(x["link"] == f"/cases/{cid}" for x in a["reply"]["suggested_actions"])
    assert "Internal analyst note" not in str(a)


def test_auditor_questions(case: Any) -> None:
    cid, client = case
    auditor = client("AUDITOR")
    a = ask(auditor, cid, "Show the case audit history.")
    cited(a)
    assert {c["source_type"] for c in a["reply"]["citations"]} == {"AUDIT"}
    a = ask(auditor, cid, "Who changed this status?")
    assert a["reply"]["facts"] and all(
        "case.status_changed" in f["text"] for f in a["reply"]["facts"]
    )
    assert ask(auditor, cid, "What evidence supports this result?")["type"] == "ANSWER"
    analyst = client("BGV_ANALYST")
    r = post(analyst, f"/api/v1/cases/{cid}/preliminary-review/explanations")
    assert r.status_code == 200, r.text
    a = ask(auditor, cid, "Show AI-generated explanations for this case.")
    cited(a)
    assert "disc-explain" in str(a["reply"]["citations"])
    assert ask(analyst, cid, "Show the case audit history.")["content"] == NOT_PERMITTED


def test_no_evidence_without_consent(case: Any, owner_engine: Any) -> None:
    cid, client = case
    with Session(owner_engine) as db:
        db.execute(
            text("UPDATE consent_records SET state = 'WITHDRAWN', withdrawn_at = now() "
                 "WHERE case_id = :c"), {"c": cid},
        )  # fmt: skip
        db.commit()
    analyst = client("BGV_ANALYST")
    for q in ("Explain the discrepancies.", "Summarize the extracted evidence.",
              "Summarize the report.", "Compare entered and extracted information."):  # fmt: skip
        assert ask(analyst, cid, q)["content"] == NO_CONSENT
    assert ask(analyst, cid, "status")["type"] == "ANSWER"


# --- candidates -----------------------------------------------------------------------------------


def test_candidate_sees_only_requested_corrections(invited: Any) -> None:
    p = accepted(invited())
    p.consent()
    c = c_start(p)
    a = c_say(p, c, "Why was this document rejected?")
    assert a["reply"]["facts"][0]["text"] == "No correction has been requested."
    assert c_say(p, c, "Explain the discrepancies.")["type"] == "ANSWER"
    for q in ("Summarize the report.", "Summarize the extracted evidence.",
              "Compare entered and extracted information.", "Show the audit history"):  # fmt: skip
        a = c_say(p, c, q)
        assert (a["type"], a["content"]) == ("REFUSAL", NOT_PERMITTED)
        assert not a["reply"]["facts"]


# --- the optional model ---------------------------------------------------------------------------


def with_model(app: FastAPI, output: Any) -> Fake:
    fake = Fake(output)
    app.state.chat_gateway = AIGateway(fake)
    return fake


def test_model_explanations_are_checked_and_recorded(
    case: Any, app: FastAPI, owner_engine: Any
) -> None:
    cid, client = case
    analyst = client("BGV_ANALYST")
    fake = with_model(app, {"claims": [
        {"text": "The designation differs between the sources.", "evidence_ids": ["D-1"]},
        {"text": "The candidate is dishonest.", "evidence_ids": ["D-1"]},
        {"text": "The employer is Zenith Systems.", "evidence_ids": ["D-1"]},
    ]})  # fmt: skip
    a = ask(analyst, cid, "Explain the employment discrepancies.")
    r = a["reply"]
    assert [e["text"] for e in r["explanations"]] == [
        "The designation differs between the sources."
    ]
    assert (r["generated_by"], r["confidence"]) == ("AI", "partially_supported")
    assert r["discrepancies"]  # recorded data comes from the database, not from the model
    sent = fake.requests[0]
    assert "100200301234" not in str(sent) and "Rahul" not in str(sent.structured_input)
    with Session(owner_engine) as db:
        m = db.execute(
            select(ChatMessage).where(ChatMessage.id == uuid.UUID(a["id"]))
        ).scalar_one()  # fmt: skip
        assert (m.model_name, m.prompt_version) == ("fake-1", "verifyai-chat-v1")
        assert m.token_usage == {"eval_count": 3}
    log = [x for x in audit_rows(owner_engine, cid) if x.action == "chat.answered"][-1]
    assert log.details["provider"] == "fake" and log.details["left_out"] == 2
    assert "designation" not in str(log.details).lower()
    # Facts never go to the model.
    ask(analyst, cid, "What is the status of this case?")
    assert len(fake.requests) == 1


@pytest.mark.parametrize("output", [AIError("x"), {"claims": "broken"}])
def test_model_failure_keeps_the_answer(case: Any, app: FastAPI, output: Any) -> None:
    cid, client = case
    with_model(app, output)
    a = ask(client("BGV_ANALYST"), cid, "Explain the discrepancies.")
    assert a["type"] == "ANSWER" and a["reply"]["discrepancies"]
    assert "temporarily unavailable" in a["reply"]["warning"]
    assert not a["reply"]["explanations"]


def test_access_is_checked_again_after_the_model(
    case: Any, app: FastAPI, owner_engine: Any
) -> None:
    cid, client = case
    analyst = client("BGV_ANALYST")
    fake = with_model(app, {"claims": []})
    original = fake.generate

    def unassign(request: Any) -> Any:
        with Session(owner_engine) as db:
            # Works only because no transaction or lock is held during the model call.
            db.execute(text("SET lock_timeout = '2s'"))
            db.get(BgvCase, uuid.UUID(cid)).assigned_analyst_id = None  # type: ignore[union-attr]
            db.commit()
        return original(request)

    fake.generate = unassign  # type: ignore[method-assign]
    c = start(analyst, cid)
    r = post(analyst, f"{API}/conversations/{c['id']}/messages",
             {"content": "Explain the discrepancies."})  # fmt: skip
    assert r.status_code == 403
    with Session(owner_engine) as db:
        rows = db.execute(
            select(ChatMessage).where(ChatMessage.conversation_id == uuid.UUID(c["id"]))
        ).scalars().all()  # fmt: skip
        assert [m.sender_type for m in rows] == ["USER"]  # no answer was stored


def test_consent_is_checked_again_after_the_model(
    case: Any, app: FastAPI, owner_engine: Any
) -> None:
    cid, client = case
    fake = with_model(app, {"claims": []})
    original = fake.generate

    def withdraw(request: Any) -> Any:
        with Session(owner_engine) as db:
            db.execute(
                text("UPDATE consent_records SET state = 'WITHDRAWN', withdrawn_at = now() "
                     "WHERE case_id = :c"), {"c": cid},
            )  # fmt: skip
            db.commit()
        return original(request)

    fake.generate = withdraw  # type: ignore[method-assign]
    a = ask(client("BGV_ANALYST"), cid, "Explain the discrepancies.")
    assert a["content"] == NO_CONSENT and not a["reply"]["discrepancies"]
