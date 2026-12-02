"""Candidate portal, Zoho Milestone 5: the candidate reviews the details HR holds about them.

Synthetic data only. The existing portal flow (consent -> information -> documents -> submit)
is unchanged; the review step is optional."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from tests.integration.test_candidate_portal import (
    REQUIRED,
    Portal,
    _token,
    accepted,
    audit_rows,
    sql_fails,
    staff,
)
from tests.integration.test_cases import hr_with_case, new_case, post
from tests.integration.test_zoho_employee_import import _import, _results, _setup
from tests.zoho_fake import FakeZoho, synthetic_employee

pytestmark = pytest.mark.integration


@pytest.fixture
def invited(app: Any, make_client: Any, make_tenant: Any) -> Any:
    """HR creates and invites a case for a manually created candidate."""

    def _make() -> Portal:
        t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
        hr = make_client()
        case = hr_with_case(hr, t, required_evidence=REQUIRED)
        assert post(hr, f"/api/v1/cases/{case['id']}/invite").status_code == 200
        return Portal(make_client(), case, t, _token(app))

    return _make


def test_candidate_confirms_or_corrects_the_details_on_file(
    invited: Any, make_client: Any, owner_engine: Engine, app_engine: Engine
) -> None:
    portal = accepted(invited())
    # No collection before consent - the review is part of the information step.
    r = portal.post("/record-review", {"confirmed": True})
    assert r.status_code == 409 and r.json()["type"].endswith("consent_required")
    assert portal.consent().status_code == 201

    me = portal.get("/me").json()
    on_file = me["record_on_file"]
    assert on_file["source"] == "VERIFYAI" and on_file["source_name"] is None
    assert on_file["email"] == me["candidate_email"] and on_file["full_name"]
    assert me["record_review"] is None

    r = portal.post("/record-review", {"confirmed": False, "note": "   "})
    assert r.status_code == 422  # a correction must say what is wrong
    assert portal.post("/record-review", {"confirmed": True, "extra": 1}).status_code == 422

    r = portal.post("/record-review", {"confirmed": True})
    assert r.status_code == 200, r.text
    assert r.json()["record_review"]["confirmed"] is True

    note = "My department is Quality Engineering, not Engineering."
    r = portal.post("/record-review", {"confirmed": False, "note": note})
    assert r.status_code == 200, r.text
    review = r.json()["record_review"]
    assert review["confirmed"] is False and review["note"] == note

    # Staff see the latest answer with the case submission.
    analyst = staff(make_client, portal.tenant, "BGV_ANALYST")
    sub = analyst.get(f"/api/v1/cases/{portal.case['id']}/submission").json()
    assert sub["record_review"]["note"] == note

    # The audit trail records the answer, never the note text.
    rows = [a for a in audit_rows(owner_engine, portal.case["id"])
            if a.action == "candidate.record_reviewed"]  # fmt: skip
    assert [(a.details or {})["confirmed"] for a in rows] == [True, False]
    assert (rows[1].details or {})["note_length"] == len(note)
    assert "Quality Engineering" not in str([a.details for a in rows])

    # Append-only: the app role cannot change or delete an answer.
    for sql in ("UPDATE candidate_record_reviews SET note = 'x'",
                "DELETE FROM candidate_record_reviews"):  # fmt: skip
        sql_fails(app_engine, "permission denied", sql, {}, org=portal.tenant.org_id)

    # The review step is optional: the existing flow still completes without it...
    portal.complete_information()
    portal.upload_required()
    assert portal.post("/submit").status_code == 200
    # ...and once submitted the answer can no longer be changed.
    assert portal.post("/record-review", {"confirmed": True}).status_code == 409


def test_zoho_imported_candidate_sees_the_hr_system_details(
    zapp: Any, zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST"))
    fake.employees = [synthetic_employee(1)]
    hr = _setup(zclient, t)
    r = _import(hr, ["ZP-1001"])
    assert _results(r) == {"ZP-1001": "CREATED"}
    case = new_case(hr, r.json()["items"][0]["candidate"]["id"])
    assert case.status_code == 201, case.text
    assert post(hr, f"/api/v1/cases/{case.json()['id']}/invite").status_code == 200

    portal = accepted(Portal(zclient(), case.json(), t, _token(zapp)))
    assert portal.consent().status_code == 201
    on_file = portal.get("/me").json()["record_on_file"]
    assert on_file["source"] == "HR_SYSTEM" and on_file["source_name"] == "Zoho People"
    assert (on_file["full_name"], on_file["position"], on_file["department"]) == (
        "Synthetic Employee 1", "Software Engineer", "Engineering",
    )  # fmt: skip
    assert on_file["expected_joining_date"] == "2021-01-15"
    assert "employee_id" not in str(on_file).lower()  # the Zoho ID is not shown to the candidate
