"""Phase 1 dashboard and case-list additions: attention cases, reviewer activity, documents
requiring review, and multi-status / outcome filters. All read-only and tenant-scoped."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSWORD, login
from tests.integration.test_candidate_portal import REQUIRED, Portal, accepted
from tests.integration.test_cases import hr_with_case, post
from verifyai.demo.scenarios import SCENARIOS, run_scenario

pytestmark = pytest.mark.integration

API = "/api/v1"


def test_attention_cases_explain_why_and_skip_closed_cases(
    client: TestClient, make_tenant: Any, make_case: Any
) -> None:
    t = make_tenant(("ADMIN",))
    ids = {
        "review": make_case(t, "ANALYST_REVIEW", "REVIEW_REQUIRED", name="Synthetic Review"),
        "incomplete": make_case(t, "PRELIMINARY_REVIEW", "INCOMPLETE", name="Synthetic Incomplete"),
        "clarify": make_case(t, "CLARIFICATION_REQUIRED", "REVIEW_REQUIRED", name="Synthetic Clar"),
        "extract": make_case(t, "EXTRACTION_REVIEW", name="Synthetic Extract"),
        "quiet": make_case(t, "INVITED", name="Synthetic Quiet"),
        "closed": make_case(t, "PRELIMINARY_REVIEW_COMPLETED", "REVIEW_REQUIRED"),
        "cancelled": make_case(t, "CANCELLED", "INCOMPLETE"),
    }
    login(client, t.email("ADMIN"))
    body = client.get(f"{API}/dashboard/overview").json()
    reasons = {r["case_id"]: r["reason"] for r in body["attention_cases"]}
    assert reasons == {
        str(ids["review"]): "REVIEW_REQUIRED",
        str(ids["incomplete"]): "INCOMPLETE",
        str(ids["clarify"]): "CLARIFICATION_PENDING",
        str(ids["extract"]): "EXTRACTION_REVIEW",
    }
    assert body["reviewer_activity"] == []


def test_overview_panels_follow_permissions(client: TestClient, make_tenant: Any) -> None:
    t = make_tenant(("HR_RECRUITER", "AUDITOR"))
    login(client, t.email("HR_RECRUITER"))
    body = client.get(f"{API}/dashboard/overview").json()
    assert body["attention_cases"] == [] and body["reviewer_activity"] == []
    assert body["document_quality"] is None  # HR has no document access


def test_documents_awaiting_review_are_counted(
    app: Any, make_client: Any, make_tenant: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST"))
    hr = make_client()
    case = hr_with_case(hr, t, required_evidence=REQUIRED,
                        assigned_analyst_id=str(t.user_id("BGV_ANALYST")))  # fmt: skip
    post(hr, f"{API}/cases/{case['id']}/invitation-link")
    token = hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["invitation_url"]
    portal = accepted(Portal(make_client(), case, t, token.rsplit("/", 1)[1]))
    assert portal.consent().status_code == 201
    portal.complete_information()
    portal.upload_required()
    assert portal.post("/submit").status_code == 200  # processed inline in tests

    analyst = login(make_client(), t.email("BGV_ANALYST"))
    summary = analyst.get(f"{API}/dashboard/summary").json()
    assert summary["documents_requiring_review"] >= 1  # extracted values await human review


def test_reviewer_activity_lists_recent_human_review_actions(
    app: Any, make_client: Any, make_tenant: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST"))
    r = run_scenario(app, SCENARIOS[1], TEST_PASSWORD, hr_email=t.email("HR_RECRUITER"),
                     analyst_email=t.email("BGV_ANALYST"))  # fmt: skip
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    activity = analyst.get(f"{API}/dashboard/overview").json()["reviewer_activity"]
    assert activity, "field reviews and extraction review completion are reviewer actions"
    assert activity[0]["action"] == "extraction_review.completed"  # newest first
    assert {a["action"] for a in activity} <= {
        "field.reviewed", "extraction_review.completed", "discrepancy.resolved",
        "clarification.requested", "report.generated", "report.approved",
    }  # fmt: skip
    assert all(a["case_reference"] == r.case_reference and a["actor_name"] for a in activity)


def test_case_list_multi_status_and_outcome_filters(
    client: TestClient, make_tenant: Any, make_case: Any
) -> None:
    t = make_tenant(("ADMIN",))
    a = make_case(t, "INVITED")
    b = make_case(t, "CONSENT_PENDING")
    c = make_case(t, "ANALYST_REVIEW", "REVIEW_REQUIRED")
    d = make_case(t, "PRELIMINARY_REVIEW", "INCOMPLETE")
    login(client, t.email("ADMIN"))

    def ids(params: list[tuple[str, str]]) -> set[str]:
        return {i["id"] for i in client.get(f"{API}/cases", params=params).json()["items"]}

    assert ids([("status", "INVITED"), ("status", "CONSENT_PENDING")]) == {str(a), str(b)}
    assert ids([("status", "INVITED")]) == {str(a)}  # single value still works
    assert ids([("outcome", "REVIEW_REQUIRED"), ("outcome", "INCOMPLETE")]) == {str(c), str(d)}
    assert ids([("outcome", "NOT_STARTED")]) == {str(a), str(b)}
    r = client.get(f"{API}/cases", params=[("outcome", "VERIFIED")])
    assert r.status_code == 422  # only the approved outcome vocabulary


def test_documents_report_which_malware_scanner_ran(make_client: Any, make_tenant: Any) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    hr = make_client()
    case = hr_with_case(hr, t, required_evidence=REQUIRED)
    post(hr, f"{API}/cases/{case['id']}/invitation-link")
    url = hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["invitation_url"]
    portal = accepted(Portal(make_client(), case, t, url.rsplit("/", 1)[1]))
    assert portal.consent().status_code == 201
    portal.complete_information()
    portal.upload_required()
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    docs = analyst.get(f"{API}/cases/{case['id']}/documents").json()
    version = docs[0]["current_version"]
    # The development stand-in is named, so the UI can show it as a limited check (not a pass).
    assert version["scan_engine"].startswith("dev-signature-scanner/")
    assert version["scanned_at"] and len(version["sha256"]) == 64
