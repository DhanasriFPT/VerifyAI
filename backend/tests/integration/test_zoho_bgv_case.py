"""Zoho People integration, Milestone 4: start a preliminary BGV case for an imported candidate.

The existing case workflow is reused unchanged; these tests check that it works for imported
candidates and that the Zoho source is visible and audited. Fake Zoho, synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers
from tests.integration.test_candidates import create as create_candidate
from tests.integration.test_cases import new_case, post
from tests.integration.test_zoho_employee_import import _import, _results, _setup
from tests.zoho_fake import FakeZoho, synthetic_employee
from verifyai.modules.audit.models import AuditLog

pytestmark = pytest.mark.integration


def _case_created(owner_engine: Any, case_id: str) -> dict[str, Any]:
    with Session(owner_engine) as db:
        details = db.execute(
            select(AuditLog.details).where(
                AuditLog.case_id == case_id, AuditLog.action == "case.created"
            )
        ).scalar_one()
    return dict(details or {})


def test_imported_candidate_starts_a_case_with_the_existing_workflow(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    hr = _setup(zclient, t)
    r = _import(hr, ["ZP-1001"])
    assert _results(r) == {"ZP-1001": "CREATED"}
    candidate_id = r.json()["items"][0]["candidate"]["id"]

    r = new_case(hr, candidate_id)
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["status"] == "DRAFT" and case["case_reference"].startswith("BGV-")
    assert case["candidate"]["zoho_employee_id"] == "ZP-1001"
    assert case["candidate"]["position"] == "Software Engineer"  # imported from Zoho
    again = hr.get(f"/api/v1/cases/{case['id']}").json()
    assert again["candidate"]["zoho_employee_id"] == "ZP-1001"

    created = _case_created(owner_engine, case["id"])
    assert created["candidate_source"] == "ZOHO_PEOPLE"
    assert "ZP-1001" not in str(created) and "example.com" not in str(created)

    # The candidate's details say which cases are still open.
    detail = hr.get(f"/api/v1/candidates/{candidate_id}").json()
    assert [(c["case_reference"], c["open"]) for c in detail["cases"]] == [
        (case["case_reference"], True)
    ]
    r = post(hr, f"/api/v1/cases/{case['id']}/cancel", {"reason": "Synthetic test cancel"})
    assert r.status_code == 200, r.text
    detail = hr.get(f"/api/v1/candidates/{candidate_id}").json()
    assert detail["cases"][0]["open"] is False

    # Re-importing the employee later does not touch the case.
    fake.employees = [synthetic_employee(1, Designation="Senior Engineer")]
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "UPDATED"}
    assert hr.get(f"/api/v1/cases/{case['id']}").json()["status"] == "CANCELLED"


def test_manually_created_candidates_are_unchanged(
    zclient: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    hr = _setup(zclient, t)
    cand = create_candidate(hr)
    r = new_case(hr, cand["id"])
    assert r.status_code == 201, r.text
    assert r.json()["candidate"]["zoho_employee_id"] is None
    assert _case_created(owner_engine, r.json()["id"])["candidate_source"] == "VERIFYAI"
    # A second case for the same candidate is still allowed by the API (existing behaviour);
    # the web app asks HR to confirm it.
    assert new_case(hr, cand["id"]).status_code == 201
    assert hr.post("/api/v1/cases", json={}, headers=csrf_headers(hr)).status_code == 422
