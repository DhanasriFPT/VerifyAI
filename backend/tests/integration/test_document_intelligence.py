"""Document intelligence end to end: processing after submission, results, human review,
authorization, consent gate, immutability and audit."""

from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests import files
from tests.conftest import csrf_headers, login
from tests.integration.test_candidate_portal import (
    EDUCATION,
    EMPLOYMENT,
    PROFILE,
    Portal,
    accepted,
    audit_rows,
    sql_fails,
)
from tests.integration.test_cases import hr_with_case, notifier, post
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField
from verifyai.modules.intelligence.pipeline import ProcessingDeps, process_case, run_pending

pytestmark = pytest.mark.integration

LETTER = files.text_pdf([[
    "Example Systems Pvt Ltd", "Date: 12 August 2023", "Experience Certificate",
    "Employee Name: Synthetic Candidate", "Employee ID: EX-1001", "Designation: Software Engineer",
    "Date of Joining: 01-07-2019", "Last Working Day: 30-06-2023",
]])  # fmt: skip
PAN_CARD = files.text_pdf([[
    "INCOME TAX DEPARTMENT", "Permanent Account Number Card", "PAN: ABCDE1234F",
    "Name: Synthetic Candidate", "Date of Birth: 12/04/1995",
]])  # fmt: skip
DEGREE = files.text_pdf([[
    "Example State University", "Degree Certificate", "Name of the Candidate: Synthetic Candidate",
    "Institution: Example Institute of Technology", "Degree: Bachelor of Technology",
    "Branch: Computer Science", "Registration Number: EIT/2015/0042", "Year of Passing: 2019",
]])  # fmt: skip
DOCS = {"EXPERIENCE_LETTER": LETTER, "IDENTITY_DOCUMENT": PAN_CARD, "DEGREE_CERTIFICATE": DEGREE}


@pytest.fixture
def case_ready(app: FastAPI, make_client, make_tenant) -> Any:
    """Factory: an invited case (with an assigned analyst) whose candidate has uploaded
    everything; ``submit=True`` also submits it."""

    def _make(submit: bool = True, docs: dict[str, tuple[bytes, str, str]] | None = None) -> Any:
        t = make_tenant(("HR_RECRUITER", "BGV_ANALYST", "AUDITOR", "ADMIN"))
        t2 = make_tenant(("BGV_ANALYST",), org=t)  # a second, unassigned analyst
        hr = make_client()
        case = hr_with_case(
            hr, t, required_evidence=sorted(DOCS), assigned_analyst_id=str(t.user_id("BGV_ANALYST"))
        )
        assert post(hr, f"/api/v1/cases/{case['id']}/invite").status_code == 200
        token = re.search(r"invitation/([A-Za-z0-9_-]+)", notifier(app).sent[-1].body)[1]  # type: ignore[index]
        portal = accepted(Portal(make_client(), case, t, token))
        portal.consent()
        assert portal.put("/profile", PROFILE).status_code == 200
        assert portal.post("/employments", EMPLOYMENT).status_code == 201
        assert portal.post("/educations", EDUCATION).status_code == 201
        assert portal.post("/information/complete").status_code == 200
        uploads = docs or {k: (v, f"{k.lower()}.pdf", "application/pdf") for k, v in DOCS.items()}
        for doc_type, (data, name, mime) in uploads.items():
            assert portal.upload(doc_type, data, name=name, mime=mime).status_code == 201
        if submit:
            r = portal.post("/submit")
            assert r.status_code == 200, r.text
        return {"tenant": t, "other_analyst": t2.email("BGV_ANALYST"), "case": case,
                "portal": portal, "hr": hr}  # fmt: skip

    return _make


def staff(make_client, email: str) -> TestClient:
    c: TestClient = make_client()
    return login(c, email)


def review(client: TestClient, case_id: str, field: dict[str, Any], **body: Any) -> Any:
    return client.post(
        f"/api/v1/cases/{case_id}/fields/{field['id']}/review",
        json={"expected_version": field["version"], **body},
        headers=csrf_headers(client),
    )


def analysis_of(client: TestClient, case_id: str, doc_type: str) -> dict[str, Any]:
    summary = client.get(f"/api/v1/cases/{case_id}/intelligence").json()
    doc = next(d for d in summary["documents"] if d["document_type"] == doc_type)
    r = client.get(f"/api/v1/cases/{case_id}/documents/{doc['document_id']}/analysis")
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def by_name(detail: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["field_name"]: f for f in detail["fields"]}


# --- processing --------------------------------------------------------------------------------


def test_submission_is_analysed_and_handed_to_human_review(
    case_ready, make_client, owner_engine
) -> None:
    ctx = case_ready()
    cid, t = ctx["case"]["id"], ctx["tenant"]
    analyst = staff(make_client, t.email("BGV_ANALYST"))
    assert analyst.get(f"/api/v1/cases/{cid}").json()["status"] == "EXTRACTION_REVIEW"

    summary = analyst.get(f"/api/v1/cases/{cid}/intelligence").json()
    assert summary["can_review"] is True and len(summary["documents"]) == 3
    for d in summary["documents"]:
        assert d["quality"] == "READABLE" and d["classified_type"] == d["document_type"]
        assert d["type_mismatch"] is False and d["fields_found"] >= 4 and d["fields_reviewed"] == 0

    letter = analysis_of(analyst, cid, "EXPERIENCE_LETTER")
    a = letter["analysis"]
    assert a["ocr_status"] == "OK" and a["ocr_language"] == "en" and a["page_count"] == 1
    assert a["prompt_versions"]["extraction"] == "doc-extract-v1" and a["provider"] == "mock"
    assert letter["pages"][0]["lines"][0]["bbox"] is not None
    f = by_name(letter)
    assert f["designation"]["value"] == "Software Engineer"
    assert f["startDate"]["normalized_value"] == "2019-07-01"
    assert f["employerName"]["normalized_value"] == "EXAMPLE SYSTEMS PVT LTD"
    for field in letter["fields"]:
        assert field["review_status"] == "PENDING" and field["model_version"].startswith("mock:")
        if field["value"] is not None:
            assert field["page"] == 1 and field["evidence_text"] and field["bounding_box"]
            assert 0 < field["confidence"] <= 1

    # Identifiers are masked in the API (the stored original document is untouched).
    pan = analysis_of(analyst, cid, "IDENTITY_DOCUMENT")
    assert "ABCDE1234F" not in str(pan)
    assert by_name(pan)["maskedIdNumber"]["value"] == "XXXXXX234X"

    rows = audit_rows(owner_engine, cid)
    analysed = [r for r in rows if r.action == "document.analyzed"]
    assert len(analysed) == 3 and {r.actor_type for r in analysed} == {"AI"}
    done = next(r for r in rows if r.action == "processing.completed")
    assert done.actor_type == "SYSTEM" and done.details["documents"] == 3
    change = [r for r in rows if r.action == "case.status_changed"][-1]
    assert (change.actor_type, change.details["to"]) == ("SYSTEM", "EXTRACTION_REVIEW")
    assert "Synthetic Candidate" not in str([r.details for r in rows if r.actor_type == "AI"])


def test_unreadable_image_still_goes_to_human_review(case_ready, make_client) -> None:
    docs = {
        "EXPERIENCE_LETTER": (LETTER, "letter.pdf", "application/pdf"),
        "IDENTITY_DOCUMENT": (files.png(), "id-photo.png", "image/png"),
        "DEGREE_CERTIFICATE": (DEGREE, "degree.pdf", "application/pdf"),
    }
    ctx = case_ready(docs=docs)
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    detail = analysis_of(analyst, ctx["case"]["id"], "IDENTITY_DOCUMENT")
    a = detail["analysis"]
    # The image was read by the OCR engine; a blank 2x2 image has no text, so nothing is guessed.
    assert (a["quality"], a["classified_type"], a["ocr_status"]) == (
        "UNREADABLE",
        "UNKNOWN",
        "NO_TEXT",
    )
    assert a["ocr_engine"].startswith("rapidocr/")
    assert detail["fields"] and all(f["value"] is None for f in detail["fields"])
    assert analyst.get(f"/api/v1/cases/{ctx['case']['id']}").json()["status"] == "EXTRACTION_REVIEW"


def test_processing_requires_active_consent(
    app: FastAPI, case_ready, make_client, owner_engine
) -> None:
    app.state.settings.process_documents_inline = False
    try:
        ctx = case_ready()
    finally:
        app.state.settings.process_documents_inline = True
    cid, portal = ctx["case"]["id"], ctx["portal"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    assert analyst.get(f"/api/v1/cases/{cid}").json()["status"] == "AI_PROCESSING"

    assert portal.post("/consent/withdraw").status_code == 200
    deps = ProcessingDeps(
        app.state.sessionmaker, app.state.document_analyzer, app.state.document_storage
    )
    assert process_case(deps, ctx["tenant"].org_id, cid) == "blocked_no_consent"
    assert analyst.get(f"/api/v1/cases/{cid}").json()["status"] == "DOCUMENTS_PENDING"
    with Session(owner_engine) as db:
        assert not db.execute(
            select(DocumentAnalysis).where(DocumentAnalysis.case_id == cid)
        ).first()
    blocked = [
        r for r in audit_rows(owner_engine, cid) if r.action == "processing.blocked_no_consent"
    ]
    assert blocked and blocked[0].outcome == "DENIED"

    # The candidate consents again and resubmits; processing then runs (via the worker entry).
    assert portal.consent().status_code == 201
    assert portal.post("/submit").status_code == 200  # inline processing is on again
    assert analyst.get(f"/api/v1/cases/{cid}").json()["status"] == "EXTRACTION_REVIEW"
    assert process_case(deps, ctx["tenant"].org_id, cid) == "skipped"  # nothing queued


def test_manual_processing_run_and_worker(app: FastAPI, case_ready, make_client) -> None:
    app.state.settings.process_documents_inline = False
    try:
        first, second = case_ready(), case_ready()
    finally:
        app.state.settings.process_documents_inline = True
    hr = first["hr"]
    cid = first["case"]["id"]
    run = f"/api/v1/cases/{cid}/processing/run"
    assert hr.post(run, headers=csrf_headers(hr)).status_code == 403  # HR cannot trigger AI
    analyst = staff(make_client, first["tenant"].email("BGV_ANALYST"))
    r = analyst.post(run, headers=csrf_headers(analyst))
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert analyst.get(f"/api/v1/cases/{cid}").json()["status"] == "EXTRACTION_REVIEW"
    assert analyst.post(run, headers=csrf_headers(analyst)).status_code == 409

    deps = ProcessingDeps(
        app.state.sessionmaker, app.state.document_analyzer, app.state.document_storage
    )
    counts = run_pending(deps, limit=500)
    assert counts.get("processed", 0) >= 1
    other = staff(make_client, second["tenant"].email("BGV_ANALYST"))
    assert (
        other.get(f"/api/v1/cases/{second['case']['id']}").json()["status"] == "EXTRACTION_REVIEW"
    )


# --- review ------------------------------------------------------------------------------------


def test_review_actions_preserve_the_original_ai_value(
    case_ready, make_client, owner_engine
) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    f = by_name(analysis_of(analyst, cid, "EXPERIENCE_LETTER"))

    ok = review(analyst, cid, f["employerName"], action="APPROVE")
    assert ok.status_code == 200 and ok.json()["review_status"] == "APPROVED"
    assert ok.json()["reviewed_value"] == f["employerName"]["value"]

    no_reason = review(analyst, cid, f["designation"], action="EDIT", value="Senior Engineer")
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"
    edited = review(analyst, cid, f["designation"], action="EDIT", value="Senior Software Engineer",
                    reason="Letter footer states the later title")  # fmt: skip
    assert edited.status_code == 200, edited.text
    e = edited.json()
    assert e["value"] == "Software Engineer"  # original AI value unchanged
    assert (e["review_status"], e["reviewed_value"]) == ("EDITED", "Senior Software Engineer")
    h = e["history"][0]
    assert h["original_ai_value"] == "Software Engineer"
    assert h["corrected_value"] == "Senior Software Engineer"
    assert h["reason"] == "Letter footer states the later title"
    assert h["reviewer_id"] == str(ctx["tenant"].user_id("BGV_ANALYST")) and h["created_at"]
    assert e["reviewed_by_name"] and e["version"] == f["designation"]["version"] + 1

    stale = review(analyst, cid, f["designation"], action="APPROVE")  # old version
    assert stale.status_code == 409
    again = review(analyst, cid, e, action="REJECT", reason="Value could not be confirmed here")
    assert again.status_code == 200
    assert [x["action"] for x in again.json()["history"]] == ["REJECT", "EDIT"]
    assert again.json()["history"][0]["previous_value"] == "Senior Software Engineer"

    assert review(analyst, cid, f["employeeId"], action="UNAVAILABLE").status_code == 422
    na = review(analyst, cid, f["employeeId"], action="UNAVAILABLE", reason="Not on this letter")
    assert na.json()["review_status"] == "UNAVAILABLE" and na.json()["reviewed_value"] is None
    same = review(analyst, cid, f["startDate"], action="EDIT", value=f["startDate"]["value"],
                  reason="No change really")  # fmt: skip
    assert same.status_code == 422

    # Masked identifiers stay masked even when a reviewer types them in full.
    pan = by_name(analysis_of(analyst, cid, "IDENTITY_DOCUMENT"))["maskedIdNumber"]
    typed = review(analyst, cid, pan, action="EDIT", value="ABCDE9999F", reason="Typed from card")
    assert typed.json()["reviewed_value"] == "XXXXXX999F"
    assert "ABCDE9999F" not in typed.text

    # Values never enter the audit log; decisions do.
    rows = [r for r in audit_rows(owner_engine, cid) if r.action == "field.reviewed"]
    assert len(rows) == 5 and {r.actor_type for r in rows} == {"USER"}
    assert "Senior Software Engineer" not in str([r.details for r in rows])
    summary = analyst.get(f"/api/v1/cases/{cid}/intelligence").json()
    letter = next(d for d in summary["documents"] if d["document_type"] == "EXPERIENCE_LETTER")
    assert letter["fields_reviewed"] == 3


def test_review_authorization(case_ready, make_client, make_tenant, owner_engine) -> None:
    ctx = case_ready()
    cid, t = ctx["case"]["id"], ctx["tenant"]
    analyst = staff(make_client, t.email("BGV_ANALYST"))
    field = by_name(analysis_of(analyst, cid, "EXPERIENCE_LETTER"))["designation"]

    hr = ctx["hr"]
    assert hr.get(f"/api/v1/cases/{cid}/intelligence").status_code == 403  # no documents:read
    assert review(hr, cid, field, action="APPROVE").status_code == 403

    auditor = staff(make_client, t.email("AUDITOR"))
    assert auditor.get(f"/api/v1/cases/{cid}/intelligence").json()["can_review"] is False
    assert review(auditor, cid, field, action="APPROVE").status_code == 403

    unassigned = staff(make_client, ctx["other_analyst"])
    assert review(unassigned, cid, field, action="APPROVE").status_code == 403
    denied = [r for r in audit_rows(owner_engine, cid) if r.action == "authz.permission_denied"]
    assert denied and denied[-1].details["attempted"] == "review_field"

    admin = staff(make_client, t.email("ADMIN"))
    assert review(admin, cid, field, action="APPROVE").status_code == 200

    outsider = staff(make_client, make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert outsider.get(f"/api/v1/cases/{cid}/intelligence").status_code == 404
    assert review(outsider, cid, field, action="APPROVE").status_code == 404


def test_review_only_during_extraction_review(case_ready, make_client) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    field = by_name(analysis_of(analyst, cid, "EXPERIENCE_LETTER"))["designation"]
    r = post(ctx["hr"], f"/api/v1/cases/{cid}/cancel", {"reason": "Synthetic: position closed"})
    assert r.status_code == 200
    assert review(analyst, cid, field, action="APPROVE").status_code == 409
    assert analysis_of(analyst, cid, "EXPERIENCE_LETTER")["can_review"] is False


def test_original_ai_output_is_immutable(case_ready, make_client, owner_engine) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    field = by_name(analysis_of(analyst, cid, "EXPERIENCE_LETTER"))["designation"]
    review(analyst, cid, field, action="EDIT", value="Lead Engineer", reason="Correction test")
    fid = field["id"]
    sql_fails(
        owner_engine,
        "immutable",
        "UPDATE extracted_fields SET value = 'x' WHERE id = :i",
        {"i": fid},
    )
    sql_fails(
        owner_engine,
        "immutable",
        "UPDATE extracted_fields SET confidence = 1 WHERE id = :i",
        {"i": fid},
    )
    sql_fails(
        owner_engine, "cannot be deleted", "DELETE FROM extracted_fields WHERE id = :i", {"i": fid}
    )
    sql_fails(
        owner_engine,
        "write-once",
        "UPDATE document_analyses SET quality = 'READABLE' WHERE case_id = :i",
        {"i": cid},
    )
    sql_fails(
        owner_engine,
        "write-once",
        "UPDATE ocr_pages SET text = 'x' WHERE analysis_id IN "
        "(SELECT id FROM document_analyses WHERE case_id = :i)",
        {"i": cid},
    )
    sql_fails(
        owner_engine, "write-once", "DELETE FROM field_reviews WHERE field_id = :i", {"i": fid}
    )
    with Session(owner_engine) as db:
        row = db.get(ExtractedField, fid)
        assert (
            row is not None
            and row.value == "Software Engineer"
            and row.reviewed_value == "Lead Engineer"
        )
