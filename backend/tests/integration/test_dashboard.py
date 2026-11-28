"""Dashboard metrics and analyst queues: definitions, tenant scoping and role access."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import login

pytestmark = pytest.mark.integration

ZERO = {
    "total_cases": 0,
    "awaiting_consent": 0,
    "awaiting_documents": 0,
    "ai_processing": 0,
    "extraction_review": 0,
    "review_required": 0,
    "clarification_pending": 0,
    "ready_for_human_verification": 0,
    "completed_preliminary_reviews": 0,
    "no_mismatch_detected": 0,
    "incomplete": 0,
    "documents_requiring_review": 0,
}


def test_summary_is_zero_for_a_new_tenant(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    assert client.get("/api/v1/dashboard/summary").json() == ZERO


def test_summary_metric_definitions(client: TestClient, make_tenant, make_case) -> None:
    t = make_tenant(("ADMIN",))
    for status, outcome in [
        ("INVITED", None),
        ("CONSENT_PENDING", None),
        ("INFORMATION_PENDING", None),
        ("DOCUMENTS_PENDING", None),
        ("AI_PROCESSING", None),
        ("EXTRACTION_REVIEW", None),
        ("ANALYST_REVIEW", "REVIEW_REQUIRED"),
        ("CLARIFICATION_REQUIRED", "REVIEW_REQUIRED"),
        ("PRELIMINARY_REVIEW", "INCOMPLETE"),
        ("READY_FOR_AUTHORITATIVE_VERIFICATION", "NO_MISMATCH_DETECTED"),
        # A completed case that once needed review is no longer counted as "review required".
        ("PRELIMINARY_REVIEW_COMPLETED", "REVIEW_REQUIRED"),
        ("CANCELLED", "REVIEW_REQUIRED"),
    ]:
        make_case(t, status, outcome)
    login(client, t.email("ADMIN"))
    assert client.get("/api/v1/dashboard/summary").json() == {
        "total_cases": 11,  # cancelled excluded
        "awaiting_consent": 2,
        "awaiting_documents": 2,
        "ai_processing": 1,
        "extraction_review": 1,
        "review_required": 2,
        "clarification_pending": 1,
        "ready_for_human_verification": 1,
        "completed_preliminary_reviews": 1,
        # Open cases only: the READY_FOR_AUTHORITATIVE_VERIFICATION case is closed.
        "no_mismatch_detected": 0,
        "incomplete": 1,
        "documents_requiring_review": 0,  # no documents in these status-only cases
    }


def test_summary_is_tenant_scoped(client: TestClient, make_tenant, make_case) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    make_case(a, "AI_PROCESSING")
    for _ in range(3):
        make_case(b, "AI_PROCESSING")
    login(client, a.email("ADMIN"))
    body = client.get("/api/v1/dashboard/summary").json()
    assert body["total_cases"] == 1 and body["ai_processing"] == 1


def test_analyst_queues(client: TestClient, make_tenant, make_case) -> None:
    t = make_tenant(("BGV_ANALYST", "ADMIN"))
    me, other = t.user_id("BGV_ANALYST"), t.user_id("ADMIN")
    mine = make_case(t, "ANALYST_REVIEW", "REVIEW_REQUIRED", analyst=me, name="Synthetic Mine")
    make_case(t, "EXTRACTION_REVIEW", analyst=other)  # someone else's
    unassigned = make_case(t, "PRELIMINARY_REVIEW", "INCOMPLETE")
    waiting = make_case(t, "CLARIFICATION_REQUIRED", "REVIEW_REQUIRED", analyst=me)
    make_case(t, "DOCUMENTS_PENDING")  # not analyst-actionable
    make_case(t, "PRELIMINARY_REVIEW_COMPLETED", "NO_MISMATCH_DETECTED", analyst=me)

    login(client, t.email("BGV_ANALYST"))
    q = client.get("/api/v1/dashboard/queues").json()
    assert [i["case_id"] for i in q["my_queue"]] == [str(mine)]
    assert [i["case_id"] for i in q["unassigned"]] == [str(unassigned)]
    assert [i["case_id"] for i in q["awaiting_candidate"]] == [str(waiting)]
    item = q["my_queue"][0]
    assert item["candidate_name"] == "Synthetic Mine"
    assert item["assigned_analyst_name"] == "Synthetic Bgv_Analyst"
    assert item["preliminary_outcome"] == "REVIEW_REQUIRED"
    assert q["unassigned"][0]["assigned_analyst_name"] is None


def test_not_started_outcome_is_null(client: TestClient, make_tenant, make_case) -> None:
    t = make_tenant(("BGV_ANALYST",))
    make_case(t, "EXTRACTION_REVIEW")
    login(client, t.email("BGV_ANALYST"))
    assert (
        client.get("/api/v1/dashboard/queues").json()["unassigned"][0]["preliminary_outcome"]
        is None
    )


def test_queues_never_include_other_tenants(client: TestClient, make_tenant, make_case) -> None:
    a, b = make_tenant(("BGV_ANALYST",)), make_tenant(("BGV_ANALYST",))
    make_case(b, "ANALYST_REVIEW")
    login(client, a.email("BGV_ANALYST"))
    q = client.get("/api/v1/dashboard/queues").json()
    assert q == {"my_queue": [], "unassigned": [], "awaiting_candidate": []}


@pytest.mark.parametrize(
    ("role", "summary", "queues"),
    [
        ("ADMIN", 200, 200),
        ("BGV_ANALYST", 200, 200),
        ("HR_RECRUITER", 200, 403),
        ("AUDITOR", 200, 403),
    ],
)
def test_dashboard_role_access(
    client: TestClient, make_tenant, role: str, summary: int, queues: int
) -> None:
    t = make_tenant((role,))
    login(client, t.email(role))
    assert client.get("/api/v1/dashboard/summary").status_code == summary
    assert client.get("/api/v1/dashboard/queues").status_code == queues


@pytest.mark.parametrize("bad", ["VERIFIED", "PASSED", "FAILED", "FRAUD", "REJECTED"])
def test_database_rejects_non_approved_outcomes(
    owner_engine: Engine, make_tenant, make_case, bad: str
) -> None:
    t = make_tenant(("ADMIN",))
    case_id = make_case(t, "ANALYST_REVIEW")
    with pytest.raises(DBAPIError, match="preliminary_outcome"), owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE bgv_cases SET preliminary_outcome = :o WHERE id = :id"),
            {"o": bad, "id": case_id},
        )


def test_database_rejects_unknown_case_status(owner_engine: Engine, make_tenant, make_case) -> None:
    t = make_tenant(("ADMIN",))
    case_id = make_case(t, "DRAFT")
    with pytest.raises(DBAPIError, match="status"), owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE bgv_cases SET status = 'APPROVED_FOR_HIRE' WHERE id = :id"),
            {"id": case_id},
        )
