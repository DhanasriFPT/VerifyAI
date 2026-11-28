"""Organisation-wide Documents and Discrepancies work lists (synthetic data only)."""

from __future__ import annotations

from typing import Any

import pytest

from tests.conftest import login
from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_document_intelligence import staff
from tests.integration.test_preliminary_comparison import approve_all, complete
from tests.integration.test_screening_api import _letter, _submitted_case

pytestmark = pytest.mark.integration

API = "/api/v1"
case_ready = _intelligence.case_ready


def test_documents_list_shows_screening_and_access(make_client: Any, make_tenant: Any) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    edited = _letter("Synthetic Person", info={"Producer": "Adobe Photoshop 25.1"}, revisions=2)
    case = _submitted_case(make_client, t, {"EXPERIENCE_LETTER": edited})
    analyst = login(make_client(), t.email("BGV_ANALYST"))

    r = analyst.get(f"{API}/documents")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["summary"]["total"] == 3 and data["summary"]["needs_attention"] == 1
    assert data["summary"]["not_screened"] == 0
    first = data["items"][0]  # documents needing attention come first
    assert first["document_label"] == "Experience letter"
    assert (
        first["screening_result"] == "MANUAL_REVIEW_REQUIRED" and first["screening_indicators"] >= 1
    )
    assert (
        first["case_reference"] == case["case_reference"] and first["scan"] == "DEVELOPMENT_SCANNER"
    )
    assert first["reading_status"] is not None

    attention = analyst.get(f"{API}/documents?view=attention").json()["items"]
    assert [d["document_label"] for d in attention] == ["Experience letter"]
    by_type = analyst.get(f"{API}/documents?document_type=DEGREE_CERTIFICATE").json()["items"]
    assert [d["document_type"] for d in by_type] == ["DEGREE_CERTIFICATE"]
    assert analyst.get(f"{API}/documents?q={case['case_reference']}").json()["items"]
    assert analyst.get(f"{API}/documents?q=no-such-candidate").json()["items"] == []

    assert login(make_client(), t.email("AUDITOR")).get(f"{API}/documents").status_code == 200
    assert login(make_client(), t.email("HR_RECRUITER")).get(f"{API}/documents").status_code == 403
    outsider = login(make_client(), make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert outsider.get(f"{API}/documents").json()["summary"]["total"] == 0
    assert make_client().get(f"{API}/documents").status_code == 401


def test_discrepancies_list_shows_latest_run_with_assessment(
    case_ready: Any, make_client: Any
) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, {("EXPERIENCE_LETTER", "designation"): "Senior Software Engineer"})
    assert complete(analyst, cid).status_code == 200

    data = analyst.get(f"{API}/discrepancies").json()
    assert data["summary"]["total"] == 2 and data["summary"]["open"] == 2
    codes = {d["code"]: d for d in data["items"]}
    assert set(codes) == {"DESIGNATION_MISMATCH", "INSTITUTION_MISMATCH"}
    assert codes["INSTITUTION_MISMATCH"]["severity"] == "MEDIUM"
    assert codes["DESIGNATION_MISMATCH"]["recommended_action"] == "MANUAL_REVIEW_REQUIRED"
    assert all(d["state"] == "OPEN" and d["case_id"] == cid for d in data["items"])
    assert data["items"][0]["severity"] == "MEDIUM"  # most severe open finding first
    assert len(analyst.get(f"{API}/discrepancies?severity=LOW").json()["items"]) == 1
    assert analyst.get(f"{API}/discrepancies?state=RESOLVED").json()["items"] == []

    hr = staff(make_client, ctx["tenant"].email("HR_RECRUITER"))
    assert hr.get(f"{API}/discrepancies").status_code == 403


def test_findings_from_earlier_runs_are_assessed_without_changing_them(
    case_ready: Any, make_client: Any, owner_engine: Any
) -> None:
    from sqlalchemy import text

    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, {("EXPERIENCE_LETTER", "designation"): "Senior Software Engineer"})
    assert complete(analyst, cid).status_code == 200
    # Simulate a run made before assessments existed (columns NULL). The write-once trigger
    # protects these rows, so it is disabled only for this setup step.
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE discrepancies DISABLE TRIGGER USER"))
        conn.execute(
            text(
                "UPDATE discrepancies SET severity = NULL, recommended_action = NULL, "
                "details = NULL WHERE case_id = :c"
            ),
            {"c": cid},
        )
        conn.execute(text("ALTER TABLE discrepancies ENABLE TRIGGER USER"))
    items = {d["code"]: d for d in analyst.get(f"{API}/discrepancies").json()["items"]}
    assert items["INSTITUTION_MISMATCH"]["severity"] == "MEDIUM"
    assert items["DESIGNATION_MISMATCH"]["recommended_action"] == "MANUAL_REVIEW_REQUIRED"
    with owner_engine.connect() as conn:
        stored = conn.execute(
            text("SELECT count(*) FROM discrepancies WHERE case_id = :c AND severity IS NULL"),
            {"c": cid},
        ).scalar()
    assert stored == 2  # the list computed the assessment; stored rows were not changed
