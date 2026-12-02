"""Zoho People employee import, Milestone 2: field mapping and preview.

Fake Zoho, synthetic data only."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_zoho_connection import _actions, _connect_oauth
from tests.zoho_fake import FakeZoho, synthetic_employee
from verifyai.modules.cases.models import Candidate
from verifyai.modules.integrations.models import IntegrationSyncLog

pytestmark = pytest.mark.integration

API = "/api/v1/integrations/zoho"


def _connected_admin(zclient: Any, tenant: Any) -> Any:
    admin = login(zclient(), tenant.email("ADMIN"))
    r, _ = _connect_oauth(admin)
    assert r.status_code == 200, r.text
    return admin


def _preview(c: Any, **body: Any) -> Any:
    return c.post(f"{API}/employees/preview", json=body, headers=csrf_headers(c))


def test_default_mapping_then_versioned_updates(
    zclient: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "AUDITOR", "HR_RECRUITER"))
    admin = login(zclient(), t.email("ADMIN"))
    v = admin.get(f"{API}/field-mapping").json()
    assert v["version_no"] is None and v["fields"]["email"] == "EmailID"
    assert v["date_format"] == "dd-MMM-yyyy" and "dd/MM/yyyy" in v["date_formats"]
    assert [x["key"] for x in v["targets"] if x["required"]] == ["external_employee_id", "email"]

    fields = {**v["fields"], "full_name": "DisplayName", "location": "LocationName"}
    r = admin.put(
        f"{API}/field-mapping",
        json={"fields": fields, "date_format": "dd/MM/yyyy"},
        headers=csrf_headers(admin),
    )
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 1 and r.json()["updated_by_name"] == "Synthetic Admin"
    # Saving the same mapping again does not create a new version.
    r = admin.put(
        f"{API}/field-mapping",
        json={"fields": fields, "date_format": "dd/MM/yyyy"},
        headers=csrf_headers(admin),
    )
    assert r.json()["version_no"] == 1
    fields["location"] = "Work_location"
    r = admin.put(
        f"{API}/field-mapping",
        json={"fields": fields, "date_format": "dd/MM/yyyy"},
        headers=csrf_headers(admin),
    )
    assert r.json()["version_no"] == 2
    with Session(owner_engine) as db:
        versions = db.execute(
            text(
                "SELECT version_no FROM integration_field_mappings WHERE organization_id = :o "
                "ORDER BY version_no"
            ),
            {"o": t.org_id},
        ).scalars()
        assert list(versions) == [1, 2]  # earlier versions are kept
    updates = [
        d for a, _, d in _actions(owner_engine, t.org_id) if a == "integration.mapping_updated"
    ]
    assert [u["version_no"] for u in updates] == [1, 2]

    # Auditors read; HR and auditors cannot change the mapping.
    auditor = login(zclient(), t.email("AUDITOR"))
    assert auditor.get(f"{API}/field-mapping").json()["version_no"] == 2
    for role in ("AUDITOR", "HR_RECRUITER"):
        c = login(zclient(), t.email(role))
        r = c.put(
            f"{API}/field-mapping",
            json={"fields": fields, "date_format": "dd/MM/yyyy"},
            headers=csrf_headers(c),
        )
        assert r.status_code == 403, role


def test_invalid_mapping_is_refused(zclient: Any, make_tenant: Any) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    r = admin.put(
        f"{API}/field-mapping",
        json={
            "fields": {"email": "EmailID", "first_name": "FirstName"},
            "date_format": "dd-MMM-yyyy",
        },
        headers=csrf_headers(admin),
    )
    assert r.status_code == 422 and r.json()["reason"] == "invalid_mapping"
    assert "Zoho employee ID" in r.json()["detail"]


def test_field_discovery_returns_names_only(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(i) for i in range(1, 4)]
    admin = _connected_admin(zclient, t)
    r = admin.post(f"{API}/fields", headers=csrf_headers(admin))
    assert r.status_code == 200
    names = r.json()
    assert {"EmployeeID", "EmailID", "Dateofjoining", "Department"} <= set(names)
    assert "tabularSections" not in names
    assert "synthetic.employee1@example.com" not in json.dumps(names)
    hr = login(zclient(), t.email("HR_RECRUITER"))
    assert hr.post(f"{API}/fields", headers=csrf_headers(hr)).status_code == 403


def test_hr_previews_employees_without_anything_being_stored(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [
        synthetic_employee(1),
        synthetic_employee(2, EmailID="not-an-email"),
        synthetic_employee(3, Dateofjoining="sometime"),
        synthetic_employee(4, EmailID="dup@example.com"),
        synthetic_employee(5, EmailID="dup@example.com"),
    ]
    _connected_admin(zclient, t)
    hr = login(zclient(), t.email("HR_RECRUITER"))
    # An existing VerifyAI candidate with the same email as Zoho employee 1.
    r = hr.post(
        "/api/v1/candidates",
        json={"full_name": "Synthetic Employee 1", "email": "Synthetic.Employee1@example.com",
              "position": "Software Engineer"},
        headers=csrf_headers(hr),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    with Session(owner_engine) as db:
        before = db.execute(
            select(func.count()).select_from(Candidate).where(Candidate.organization_id == t.org_id)
        ).scalar_one()

    r = _preview(hr, start=1, limit=50)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"]
    assert [i["external_employee_id"] for i in items] == [
        "ZP-1001",
        "ZP-1002",
        "ZP-1003",
        "ZP-1004",
        "ZP-1005",
    ]
    first = items[0]
    assert first["full_name"] == "Synthetic Employee 1" and first["joining_date"] == "2021-01-15"
    assert first["zoho_record_id"] == "900001" and first["ready"] is True
    assert first["existing_candidate"]["candidate_code"]
    assert first["existing_candidate"]["match"] == "EMAIL" and first["action"] == "LINK"
    assert [i["action"] for i in items[1:]] == ["BLOCKED", "CREATE", "BLOCKED", "BLOCKED"]
    assert items[1]["ready"] is False and "Email is not a valid address." in items[1]["issues"]
    assert items[2]["ready"] is True and items[2]["joining_date"] is None and items[2]["issues"]
    assert all("same email" in " ".join(i["issues"]) for i in items[3:])
    assert body["summary"] == {
        "fetched": 5,
        "ready": 2,
        "with_issues": 3,
        "already_in_verifyai": 1,
        "already_linked": 0,
    }
    assert body["next_start"] is None and body["mapping_version"] is None
    assert body["missing_source_fields"] == []

    # Nothing was created or stored: the candidate count is unchanged; only counts are logged.
    with Session(owner_engine) as db:
        after = db.execute(
            select(func.count()).select_from(Candidate).where(Candidate.organization_id == t.org_id)
        ).scalar_one()
        logs = (
            db.execute(
                select(IntegrationSyncLog).where(
                    IntegrationSyncLog.organization_id == t.org_id,
                    IntegrationSyncLog.kind == "EMPLOYEE_PREVIEW",
                )
            )
            .scalars()
            .all()
        )
    assert after == before
    assert [(lg.status, lg.summary) for lg in logs] == [("SUCCEEDED", body["summary"])]
    audit = [
        d for a, _, d in _actions(owner_engine, t.org_id) if a == "integration.employees_previewed"
    ]
    assert audit[0]["fetched"] == 5
    dumped = json.dumps(audit)
    assert "example.com" not in dumped and "Synthetic Employee" not in dumped


def test_preview_pages_and_reports_unmapped_fields(
    zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN",))
    fake.employees = [synthetic_employee(i) for i in range(1, 6)]
    admin = _connected_admin(zclient, t)
    fields = admin.get(f"{API}/field-mapping").json()["fields"]
    admin.put(
        f"{API}/field-mapping",
        json={"fields": {**fields, "location": "LocationName"}, "date_format": "dd-MMM-yyyy"},
        headers=csrf_headers(admin),
    )
    p1 = _preview(admin, start=1, limit=2).json()
    assert [i["external_employee_id"] for i in p1["items"]] == ["ZP-1001", "ZP-1002"]
    assert p1["next_start"] == 3 and p1["mapping_version"] == 1
    assert p1["missing_source_fields"] == ["location"]  # Zoho did not return LocationName
    p3 = _preview(admin, start=p1["next_start"] + 2, limit=2).json()
    assert [i["external_employee_id"] for i in p3["items"]] == ["ZP-1005"]
    assert p3["next_start"] is None


def test_preview_search_by_email_and_employee_id(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN",))
    fake.employees = [synthetic_employee(i) for i in range(1, 4)]
    admin = _connected_admin(zclient, t)
    r = _preview(admin, search_by="email", search="synthetic.employee2@example.com")
    assert [i["external_employee_id"] for i in r.json()["items"]] == ["ZP-1002"]
    req = fake.calls("/people/api/forms/employee/getRecords")[-1]
    assert req.url.params["SearchColumn"] == "EMPLOYEEMAILALIAS"
    r = _preview(admin, search_by="employee_id", search="ZP-1003")
    assert [i["full_name"] for i in r.json()["items"]] == ["Synthetic Employee 3"]
    r = _preview(admin, search_by="employee_id", search="ZP-9999")
    assert r.status_code == 200 and r.json()["items"] == [] and "no matching" in r.json()["note"]
    audit = [
        d for a, _, d in _actions(owner_engine, t.org_id) if a == "integration.employees_previewed"
    ]
    assert {d["search_column"] for d in audit} == {"EMPLOYEEMAILALIAS", "EMPLOYEEID"}
    assert "ZP-1003" not in json.dumps(audit) and "employee2" not in json.dumps(audit)


def test_preview_requires_a_connection_and_the_import_permission(
    zclient: Any, make_tenant: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    hr = login(zclient(), t.email("HR_RECRUITER"))
    r = _preview(hr)
    assert r.status_code == 409 and r.json()["reason"] == "not_connected"
    assert "Ask an administrator" in r.json()["detail"]
    for role in ("BGV_ANALYST", "AUDITOR"):
        c = login(zclient(), t.email(role))
        assert _preview(c).status_code == 403, role


def test_zoho_failure_during_preview_is_recorded(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN",))
    admin = _connected_admin(zclient, t)
    fake.people_status = 503
    r = _preview(admin)
    assert r.status_code == 422 and r.json()["reason"] == "unavailable"
    with Session(owner_engine) as db:
        log = db.execute(
            select(IntegrationSyncLog).where(
                IntegrationSyncLog.organization_id == t.org_id,
                IntegrationSyncLog.kind == "EMPLOYEE_PREVIEW",
            )
        ).scalar_one()
    assert (log.status, log.error_code) == ("FAILED", "unavailable")
    history = admin.get(f"{API}/history").json()
    assert history[0]["kind"] == "EMPLOYEE_PREVIEW" and history[0]["status"] == "FAILED"


def test_preview_is_rate_limited(zclient: Any, zapp: Any, make_tenant: Any) -> None:
    from verifyai.core.rate_limit import SlidingWindowLimiter

    zapp.state.zoho_preview_limiter = SlidingWindowLimiter(2, 300)
    t = make_tenant(("ADMIN",))
    admin = _connected_admin(zclient, t)
    assert _preview(admin).status_code == 200
    assert _preview(admin).status_code == 200
    assert _preview(admin).status_code == 429


def test_mappings_are_isolated_and_write_once(
    zclient: Any, make_tenant: Any, app_engine: Any
) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    admin_a = login(zclient(), a.email("ADMIN"))
    fields = admin_a.get(f"{API}/field-mapping").json()["fields"]
    admin_a.put(
        f"{API}/field-mapping",
        json={"fields": fields, "date_format": "dd/MM/yyyy"},
        headers=csrf_headers(admin_a),
    )
    admin_b = login(zclient(), b.email("ADMIN"))
    assert admin_b.get(f"{API}/field-mapping").json()["version_no"] is None
    for stmt in (
        "UPDATE integration_field_mappings SET date_format = 'x'",
        "DELETE FROM integration_field_mappings",
    ):
        with Session(app_engine) as db:
            db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(a.org_id)})
            with pytest.raises(DBAPIError):
                db.execute(text(stmt))
            db.rollback()
