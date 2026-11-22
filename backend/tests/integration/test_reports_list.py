"""Reports list API: counts and rows come from stored reports, visibility follows the individual
report rule (drafts for reviewers, approved only for HR), and tenants are isolated."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI

from tests.conftest import TEST_PASSWORD, login
from verifyai.demo.report_scenarios import REPORT_SCENARIOS, run_report_scenario

pytestmark = pytest.mark.integration

API = "/api/v1/reports"
BY_KEY = {s.key: s for s in REPORT_SCENARIOS}
# Approved: N1 (no mismatch), R1 (review required), I1 (incomplete). Draft: R2. Processing: P1.
KEYS = ("N1", "R1", "I1", "R2", "P1")


@pytest.fixture
def seeded(app: FastAPI, make_tenant: Any) -> Any:
    t = make_tenant()
    results = {}
    for key in KEYS:
        s = BY_KEY[key]
        app.state.settings = app.state.settings.model_copy(
            update={"process_documents_inline": s.process}
        )
        results[key] = run_report_scenario(app, s, TEST_PASSWORD, hr_email=t.email("HR_RECRUITER"),
                                           analyst_email=t.email("BGV_ANALYST"))  # fmt: skip
    return t, results


def test_reviewer_sees_every_latest_report_with_counts(seeded: Any, make_client: Any) -> None:
    t, results = seeded
    body = login(make_client(), t.email("BGV_ANALYST")).get(API).json()
    s = body["summary"]
    by_type = {f["code"]: f["count"] for f in s.pop("findings_by_type")}
    assert by_type == {
        "EMPLOYMENT_END_DATE_MISMATCH": 1,
        "MISSING_DOCUMENT": 1,
        "GRADUATION_YEAR_MISMATCH": 1,
    }
    assert s == {
        "total_cases": 5, "processing": 1, "reports": 4, "no_mismatch_detected": 1,
        "review_required": 2, "incomplete": 1, "approved": 3, "awaiting_approval": 1,
    }  # fmt: skip
    rows = {r["case_reference"]: r for r in body["items"]}
    assert results["P1"].case_reference not in rows  # no report while processing
    r1 = rows[results["R1"].case_reference]
    assert r1["outcome"] == "REVIEW_REQUIRED" and r1["report_status"] == "APPROVED"
    assert r1["findings"] == 1 and r1["open_findings"] == 0 and r1["is_synthetic"]
    assert r1["candidate_name"] == "Vivek Menon"
    r2 = rows[results["R2"].case_reference]
    assert r2["report_status"] == "DRAFT" and r2["open_findings"] == 1


def test_filters(seeded: Any, make_client: Any) -> None:
    t, results = seeded
    c = login(make_client(), t.email("BGV_ANALYST"))
    refs = lambda q: {r["case_reference"] for r in c.get(API, params=q).json()["items"]}  # noqa: E731
    assert refs({"outcome": "INCOMPLETE"}) == {results["I1"].case_reference}
    assert refs({"status": "DRAFT"}) == {results["R2"].case_reference}
    assert refs({"q": "vivek"}) == {results["R1"].case_reference}
    assert c.get(API, params={"outcome": "VERIFIED"}).status_code == 422
    # Summary is not affected by filters.
    assert c.get(API, params={"outcome": "INCOMPLETE"}).json()["summary"]["reports"] == 4


def test_hr_sees_approved_reports_only(seeded: Any, make_client: Any) -> None:
    t, results = seeded
    body = login(make_client(), t.email("HR_RECRUITER")).get(API).json()
    refs = {r["case_reference"] for r in body["items"]}
    assert results["R2"].case_reference not in refs
    assert body["summary"]["reports"] == 3 and body["summary"]["awaiting_approval"] == 0


def test_other_tenants_reports_are_invisible(seeded: Any, make_tenant: Any, make_client: Any
                                             ) -> None:  # fmt: skip
    other = make_tenant()
    body = login(make_client(), other.email("BGV_ANALYST")).get(API).json()
    assert body["items"] == [] and body["summary"]["total_cases"] == 0


def test_requires_staff_session(client: Any) -> None:
    assert client.get(API).status_code == 401
