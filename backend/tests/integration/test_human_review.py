"""Human review end to end: AI explanations, clarification with the candidate (response and
additional evidence), resolutions, the preliminary report and its approval."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests import files
from tests.conftest import csrf_headers
from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_candidate_portal import Portal, accepted, audit_rows, sql_fails
from tests.integration.test_cases import notifier
from tests.integration.test_document_intelligence import staff
from tests.integration.test_preliminary_comparison import approve_all, complete
from verifyai.ai.base import AITask
from verifyai.db.session import set_tenant_context
from verifyai.modules.discrepancies.evidence import load_case_evidence
from verifyai.modules.discrepancies.review_domain import REPORT_DISCLAIMER
from verifyai.modules.discrepancies.review_models import DiscrepancyExplanation

pytestmark = pytest.mark.integration

case_ready = _intelligence.case_ready  # shared fixture: a submitted, analysed case
API = "/api/v1/cases"
DESIGNATION_EDIT = {("EXPERIENCE_LETTER", "designation"): "Senior Software Engineer"}


def post(client: TestClient, path: str, json: Any = None) -> Any:
    return client.post(f"{API}{path}", json=json, headers=csrf_headers(client))


def compared(case_ready: Any, make_client: Any) -> tuple[dict[str, Any], TestClient, str]:
    """A case in PRELIMINARY_REVIEW with DESIGNATION_MISMATCH and INSTITUTION_MISMATCH."""
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, DESIGNATION_EDIT)
    assert complete(analyst, cid).status_code == 200
    return ctx, analyst, cid


def workspace(client: TestClient, cid: str) -> dict[str, Any]:
    r = client.get(f"{API}/{cid}/preliminary-review")
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def disc(view: dict[str, Any], code: str) -> dict[str, Any]:
    return next(d for d in view["run"]["discrepancies"] if d["code"] == code)


def review_of(view: dict[str, Any], did: str) -> dict[str, Any]:
    return next(r for r in view["review"]["discrepancies"] if r["discrepancy_id"] == did)


def resolve(client: TestClient, cid: str, did: str, resolution: str, version: int = 0,
            note: str = "Checked against the original document.") -> Any:  # fmt: skip
    return post(client, f"/{cid}/discrepancies/{did}/resolutions",
                {"resolution": resolution, "note": note, "expected_version": version})  # fmt: skip


# --- AI explanations ------------------------------------------------------------------------------


def test_explanations_are_neutral_evidence_free_and_stored(
    case_ready, make_client, owner_engine
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    r = post(analyst, f"/{cid}/preliminary-review/explanations")
    assert r.status_code == 200, r.text
    assert r.json() == {"generated": 4, "template_fallbacks": 0}  # 2 discrepancies + 2 sections

    view = workspace(analyst, cid)
    d = review_of(view, disc(view, "DESIGNATION_MISMATCH")["id"])
    e = d["explanation"]
    assert e["source"] == "AI" and e["prompt_version"] == "disc-explain-v1"
    assert e["text"] == (
        "The candidate-declared designation differs from the information extracted from the "
        "submitted experience letter. Human review is required."
    )
    employment_key = next(k for k in view["review"]["section_explanations"] if "employment" in k)
    assert view["review"]["section_explanations"][employment_key]["text"].endswith(
        "Human review is required."
    )
    # The model never received candidate values, so none can appear in its prose.
    for text in [x["explanation"]["text"] for x in view["review"]["discrepancies"]]:
        assert "Software Engineer" not in text and "Synthetic" not in text
    done = next(a for a in audit_rows(owner_engine, cid) if a.action == "explanations.generated")
    assert done.details == {
        "run_id": view["run"]["id"], "generated": 4, "template_fallbacks": 0,
    }  # fmt: skip
    # Explanations never change the discrepancies or their review state.
    assert view["review"]["open_count"] == 2 and view["case_status"] == "PRELIMINARY_REVIEW"


def test_refused_ai_output_falls_back_to_template(
    app: FastAPI, case_ready, make_client, owner_engine
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    provider = app.state.ai_gateway.provider
    provider.register(
        AITask.EXPLAIN_DISCREPANCY,
        lambda _r: {"explanation": "The candidate lied about the designation. Human review is "
                                   "required."},
    )  # fmt: skip
    r = post(analyst, f"/{cid}/preliminary-review/explanations")
    assert r.json() == {"generated": 4, "template_fallbacks": 4}
    with Session(owner_engine) as db:
        rows = list(db.execute(
            select(DiscrepancyExplanation).where(DiscrepancyExplanation.case_id == cid)
        ).scalars())  # fmt: skip
    assert {(x.source, x.fallback_reason) for x in rows} == {("TEMPLATE", "language_policy")}
    assert all("lied" not in x.text for x in rows)


# --- clarification, additional evidence, resolution, report ---------------------------------------


def test_full_review_loop(app: FastAPI, case_ready, make_client, owner_engine) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    view = workspace(analyst, cid)
    designation = disc(view, "DESIGNATION_MISMATCH")["id"]
    institution = disc(view, "INSTITUTION_MISMATCH")["id"]
    assert view["review"]["can_act"] is True and view["review"]["reviewed_outcome"] == (
        "REVIEW_REQUIRED"
    )

    # Messages to the candidate must be neutral.
    bad = post(
        analyst,
        f"/{cid}/clarifications",
        {"discrepancy_ids": [designation], "message": "Your letter looks fake, explain."},
    )
    assert bad.status_code == 422
    msg = "Please explain the designation shown on your experience letter."
    r = post(analyst, f"/{cid}/clarifications", {"discrepancy_ids": [designation], "message": msg})
    assert r.status_code == 201, r.text
    assert analyst.get(f"{API}/{cid}").json()["status"] == "CLARIFICATION_REQUIRED"
    sent = notifier(app).sent[-1]
    assert sent.kind == "clarification_request" and "not a decision" in sent.body
    token = re.search(r"invitation/([A-Za-z0-9_-]+)", sent.body)[1]  # type: ignore[index]

    # The candidate opens the new link, sees only the analyst's message, adds evidence, replies.
    portal = accepted(Portal(make_client(), ctx["case"], ctx["tenant"], token))
    assert portal.get("/me").json()["stage"] == "CLARIFICATION"
    [req] = portal.get("/clarifications").json()
    assert req["message"] == msg and req["can_respond"] is True
    assert "DESIGNATION_MISMATCH" not in str(req)  # no internal review data
    assert portal.post("/clarifications/response", {"response_text": "  "}).status_code == 422
    up = portal.upload("RELIEVING_LETTER", files.pdf("Synthetic relieving letter"),
                       name="relieving.pdf", path="/clarifications/documents")  # fmt: skip
    assert up.status_code == 201, up.text
    assert up.json()[0]["attachments"][0]["original_filename"] == "relieving.pdf"
    # Ordinary uploads stay closed after submission.
    assert portal.upload("PAYSLIP", files.pdf("x"), name="p.pdf").status_code == 409
    answer = "My title changed to Senior Software Engineer in 2021; the relieving letter shows it."
    r = portal.post("/clarifications/response", {"response_text": answer})
    assert r.status_code == 200, r.text
    assert r.json()[0]["status"] == "RESPONDED" and r.json()[0]["can_respond"] is False
    assert portal.post("/clarifications/response", {"response_text": "again"}).status_code == 409
    assert portal.get("/me").json()["stage"] == "SUBMITTED"

    view = workspace(analyst, cid)
    assert view["case_status"] == "ANALYST_REVIEW"
    [c] = view["review"]["clarifications"]
    assert c["status"] == "RESPONDED" and c["response_text"] == answer
    assert c["attachments"][0]["document_type"] == "RELIEVING_LETTER"
    assert review_of(view, designation)["clarification_request_ids"] == [c["id"]]
    # Additional evidence is reviewed by people, not fed into the comparison engine.
    with Session(owner_engine) as db:
        set_tenant_context(db, ctx["tenant"].org_id, None)
        assert len(load_case_evidence(db, cid, date.today()).documents) == 3

    # Resolutions.
    assert resolve(analyst, cid, institution, "ADDITIONAL_EVIDENCE_RECEIVED").status_code == 422
    assert resolve(analyst, cid, designation, "ADDITIONAL_EVIDENCE_RECEIVED").status_code == 200
    r = resolve(
        analyst,
        cid,
        institution,
        "REQUIRES_AUTHORITATIVE_VERIFICATION",
        note="Header shows the parent university name; confirm with the institution.",
    )
    assert r.status_code == 200 and r.json()["state"] == "FOLLOW_UP"
    view = workspace(analyst, cid)
    assert view["review"]["open_count"] == 0 and view["review"]["follow_up_count"] == 1
    assert view["review"]["reviewed_outcome"] == "REVIEW_REQUIRED"

    # HR cannot see a draft report.
    hr = ctx["hr"]
    assert hr.get(f"{API}/{cid}/report").json()["report"] is None

    # Report.
    r = post(analyst, f"/{cid}/report")
    assert r.status_code == 201, r.text
    rep = r.json()["report"]
    assert rep["status"] == "DRAFT" and rep["can_approve"] is True and rep["is_current"] is True
    content = rep["content"]
    assert content["disclaimer"] == REPORT_DISCLAIMER
    for key in ("candidate", "case", "consent", "documents_received", "identity_review",
                "employment_review", "education_review", "uan_review", "open_discrepancies",
                "resolved_discrepancies", "missing_information", "low_confidence_fields",
                "human_verification_requirements", "evidence_references"):  # fmt: skip
        assert key in content, key
    assert [d["code"] for d in content["resolved_discrepancies"]] == ["DESIGNATION_MISMATCH"]
    [follow] = content["open_discrepancies"]
    assert follow["resolution"]["type"] == "REQUIRES_AUTHORITATIVE_VERIFICATION"
    assert any("Institution differs" in x for x in content["human_verification_requirements"])
    received = {d["received_as"] for d in content["documents_received"]}
    assert received == {"SUBMISSION", "CLARIFICATION"}
    assert content["evidence_references"] and all(
        re.fullmatch(r"E\d+", ref) for d in content["resolved_discrepancies"]
        for ref in d["evidence_refs"]
    )  # fmt: skip
    assert content["clarifications"][0]["response"] == answer
    assert "ABCDE1234F" not in str(content)  # identifiers stay masked

    bad = post(
        analyst, f"/{cid}/report/{rep['id']}/approve", {"content_sha256": "0" * 64, "confirm": True}
    )
    assert bad.status_code == 409
    r = post(
        analyst,
        f"/{cid}/report/{rep['id']}/approve",
        {"content_sha256": rep["content_sha256"], "confirm": True},
    )
    assert r.status_code == 200, r.text
    approved = r.json()["report"]
    assert approved["status"] == "APPROVED" and approved["approved_by_name"]
    case = analyst.get(f"{API}/{cid}").json()
    assert case["status"] == "READY_FOR_AUTHORITATIVE_VERIFICATION"
    assert case["preliminary_outcome"] == "REVIEW_REQUIRED"
    assert hr.get(f"{API}/{cid}/report").json()["report"]["status"] == "APPROVED"
    again = post(
        analyst,
        f"/{cid}/report/{rep['id']}/approve",
        {"content_sha256": rep["content_sha256"], "confirm": True},
    )
    assert again.status_code == 409

    actions = [a.action for a in audit_rows(owner_engine, cid)]
    for a in ("clarification.requested", "clarification.evidence_uploaded",
              "clarification.responded", "discrepancy.resolved", "report.generated",
              "report.approved"):  # fmt: skip
        assert a in actions, a
    # Free text never reaches the audit log.
    details = str([a.details for a in audit_rows(owner_engine, cid)])
    assert msg not in details and answer not in details and "parent university" not in details


def test_resolution_history_and_report_freshness(case_ready, make_client) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    view = workspace(analyst, cid)
    designation = disc(view, "DESIGNATION_MISMATCH")["id"]
    institution = disc(view, "INSTITUTION_MISMATCH")["id"]

    assert resolve(analyst, cid, designation, "NO_MATERIAL_DIFFERENCE",
                   note="short").status_code == 422  # fmt: skip
    assert resolve(analyst, cid, designation, "NO_MATERIAL_DIFFERENCE",
                   note="The candidate is dishonest about this.").status_code == 422  # fmt: skip
    assert resolve(analyst, cid, designation, "NO_MATERIAL_DIFFERENCE").status_code == 200
    assert analyst.get(f"{API}/{cid}").json()["status"] == "ANALYST_REVIEW"  # review started
    assert resolve(analyst, cid, designation, "ACCEPTABLE_EXPLANATION").status_code == 409  # stale
    r = resolve(analyst, cid, designation, "ACCEPTABLE_EXPLANATION", version=1)
    assert r.status_code == 200
    out = r.json()
    assert out["resolution"]["version_no"] == 2 and [h["resolution"] for h in out["history"]] == [
        "ACCEPTABLE_EXPLANATION", "NO_MATERIAL_DIFFERENCE"]  # fmt: skip

    # A report with an open discrepancy cannot be approved.
    rep = post(analyst, f"/{cid}/report").json()["report"]
    assert rep["can_approve"] is False and rep["outcome"] == "REVIEW_REQUIRED"
    r = post(
        analyst,
        f"/{cid}/report/{rep['id']}/approve",
        {"content_sha256": rep["content_sha256"], "confirm": True},
    )
    assert r.status_code == 422 and "need a decision" in r.json()["detail"]

    # Deciding afterwards makes that version out of date.
    assert (
        resolve(
            analyst,
            cid,
            institution,
            "AI_EXTRACTION_CORRECTED",
            note="The header line is a parent body, not the institution.",
        ).status_code
        == 200
    )
    stale = analyst.get(f"{API}/{cid}/report").json()["report"]
    assert stale["is_current"] is False and stale["can_approve"] is False
    r = post(
        analyst,
        f"/{cid}/report/{rep['id']}/approve",
        {"content_sha256": rep["content_sha256"], "confirm": True},
    )
    assert r.status_code == 409
    rep2 = post(analyst, f"/{cid}/report").json()["report"]
    assert rep2["version_no"] == 2 and rep2["outcome"] == "NO_MISMATCH_DETECTED"
    # An older version cannot be approved once a newer one exists.
    r = post(
        analyst,
        f"/{cid}/report/{rep['id']}/approve",
        {"content_sha256": rep["content_sha256"], "confirm": True},
    )
    assert r.status_code == 409
    r = post(
        analyst,
        f"/{cid}/report/{rep2['id']}/approve",
        {"content_sha256": rep2["content_sha256"], "confirm": True},
    )
    assert r.status_code == 200
    assert analyst.get(f"{API}/{cid}").json()["preliminary_outcome"] == "NO_MISMATCH_DETECTED"
    # Nothing can be changed after approval.
    assert resolve(analyst, cid, institution, "ACCEPTABLE_EXPLANATION", version=1).status_code == (
        409
    )


def test_authorization(case_ready, make_client, make_tenant, owner_engine) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    did = disc(workspace(analyst, cid), "DESIGNATION_MISMATCH")["id"]
    hr = ctx["hr"]
    assert post(hr, f"/{cid}/preliminary-review/explanations").status_code == 403
    assert resolve(hr, cid, did, "NO_MATERIAL_DIFFERENCE").status_code == 403
    assert hr.get(f"{API}/{cid}/clarifications").status_code == 403
    assert post(hr, f"/{cid}/report").status_code == 403

    auditor = staff(make_client, ctx["tenant"].email("AUDITOR"))
    assert workspace(auditor, cid)["review"]["can_act"] is False
    assert auditor.get(f"{API}/{cid}/clarifications").status_code == 200
    assert auditor.get(f"{API}/{cid}/report").json()["can_generate"] is False
    assert resolve(auditor, cid, did, "NO_MATERIAL_DIFFERENCE").status_code == 403

    other = staff(make_client, ctx["other_analyst"])
    assert resolve(other, cid, did, "NO_MATERIAL_DIFFERENCE").status_code == 403
    assert (
        post(
            other,
            f"/{cid}/clarifications",
            {"discrepancy_ids": [did], "message": "Please explain this item."},
        ).status_code
        == 403
    )
    denied = [a for a in audit_rows(owner_engine, cid) if a.action == "authz.permission_denied"]
    assert {a.details["attempted"] for a in denied} >= {"resolve_discrepancy",
                                                        "request_clarification"}  # fmt: skip

    outsider = staff(make_client, make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert outsider.get(f"{API}/{cid}/clarifications").status_code == 404
    assert outsider.get(f"{API}/{cid}/report").status_code == 404
    assert resolve(outsider, cid, did, "NO_MATERIAL_DIFFERENCE").status_code == 404


def test_review_records_are_write_once(case_ready, make_client, owner_engine) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    did = disc(workspace(analyst, cid), "DESIGNATION_MISMATCH")["id"]
    post(analyst, f"/{cid}/preliminary-review/explanations")
    resolve(analyst, cid, did, "NO_MATERIAL_DIFFERENCE")
    post(analyst, f"/{cid}/report")
    for table, column in (("discrepancy_explanations", "text"),
                          ("discrepancy_resolutions", "note"),
                          ("preliminary_reports", "outcome")):  # fmt: skip
        value = "'NO_MISMATCH_DETECTED'" if column == "outcome" else "'changed text here'"
        sql_fails(
            owner_engine,
            "write-once",
            f"UPDATE {table} SET {column} = {value} WHERE case_id = :i",
            {"i": cid},
        )
        sql_fails(owner_engine, "write-once", f"DELETE FROM {table} WHERE case_id = :i", {"i": cid})
    sql_fails(
        owner_engine, "disclaimer_present",
        "INSERT INTO preliminary_reports (organization_id, case_id, run_id, version_no, outcome,"
        " content, content_sha256, generated_by) SELECT organization_id, case_id, run_id, 99,"
        " outcome, '{}'::jsonb, 'x', generated_by FROM preliminary_reports WHERE case_id = :i",
        {"i": cid},
    )  # fmt: skip
    sql_fails(
        owner_engine, "resolution",
        "INSERT INTO discrepancy_resolutions (organization_id, case_id, discrepancy_id,"
        " version_no, resolution, note, resolved_by) SELECT organization_id, case_id,"
        " discrepancy_id, 9, 'CANDIDATE_REJECTED', 'some long note', resolved_by"
        " FROM discrepancy_resolutions WHERE case_id = :i",
        {"i": cid},
    )  # fmt: skip
