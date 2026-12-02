"""Zoho People employee import, Milestone 3: candidate mapping and duplicate protection.

Fake Zoho, synthetic data only."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_zoho_connection import _actions, _conn, _connect_oauth
from tests.zoho_fake import FakeZoho, synthetic_employee
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.cases.models import Candidate
from verifyai.modules.integrations.models import ExternalCandidateMapping, IntegrationSyncLog

pytestmark = pytest.mark.integration

API = "/api/v1/integrations/zoho"


def _setup(zclient: Any, tenant: Any) -> Any:
    admin = login(zclient(), tenant.email("ADMIN"))
    r, _ = _connect_oauth(admin)
    assert r.status_code == 200, r.text
    return login(zclient(), tenant.email("HR_RECRUITER"))


def _import(c: Any, ids: list[str], **body: Any) -> Any:
    payload = {"start": 1, "limit": 50, "employee_ids": ids, **body}
    return c.post(f"{API}/employees/import", json=payload, headers=csrf_headers(c))


def _results(r: Any) -> dict[str, str]:
    assert r.status_code == 200, r.text
    return {i["external_employee_id"]: i["result"] for i in r.json()["items"]}


def _count(owner_engine: Any, org_id: Any) -> int:
    with Session(owner_engine) as db:
        return db.execute(
            select(func.count()).select_from(Candidate).where(Candidate.organization_id == org_id)
        ).scalar_one()


def _candidate_audit(owner_engine: Any, org_id: Any) -> list[tuple[str, dict[str, Any]]]:
    with Session(owner_engine) as db:
        rows = db.execute(
            select(AuditLog.action, AuditLog.details)
            .where(
                AuditLog.organization_id == org_id,
                AuditLog.entity_type == "candidate",
                AuditLog.action != "candidate.viewed",
            )
            .order_by(AuditLog.seq)
        ).all()
    return [(a, d or {}) for a, d in rows]


def _manual_candidate(hr: Any, email: str, position: str = "Manual Position") -> dict[str, Any]:
    r = hr.post(
        "/api/v1/candidates",
        json={"full_name": "Manually Added", "email": email, "position": position},
        headers=csrf_headers(hr),
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_import_creates_candidates_and_links_them(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1), synthetic_employee(2), synthetic_employee(3)]
    hr = _setup(zclient, t)

    r = _import(hr, ["ZP-1001", "ZP-1002"])
    assert _results(r) == {"ZP-1001": "CREATED", "ZP-1002": "CREATED"}
    body = r.json()
    assert body["summary"]["created"] == 2 and body["summary"]["selected"] == 2
    item = body["items"][0]
    assert item["candidate"]["candidate_code"].startswith("CAND-")
    assert set(item["changed_fields"]) == {
        "full_name", "phone", "position", "department", "expected_joining_date",
    }  # fmt: skip

    with Session(owner_engine) as db:
        cand = db.execute(
            select(Candidate).where(
                Candidate.organization_id == t.org_id,
                Candidate.email == "synthetic.employee1@example.com",
            )
        ).scalar_one()
        assert (cand.full_name, cand.position, cand.department) == (
            "Synthetic Employee 1", "Software Engineer", "Engineering",
        )  # fmt: skip
        assert cand.phone == "+91 90000 10001"
        assert cand.expected_joining_date == date(2021, 1, 15)
        links = db.execute(
            select(ExternalCandidateMapping).where(
                ExternalCandidateMapping.organization_id == t.org_id
            )
        ).scalars().all()  # fmt: skip
        assert sorted(x.external_employee_id for x in links) == ["ZP-1001", "ZP-1002"]
        assert {x.link_method for x in links} == {"CREATED"}
        assert {x.external_record_id for x in links} == {"900001", "900002"}
        log = db.execute(
            select(IntegrationSyncLog).where(
                IntegrationSyncLog.organization_id == t.org_id,
                IntegrationSyncLog.kind == "EMPLOYEE_IMPORT",
            )
        ).scalar_one()
        assert log.status == "SUCCEEDED" and log.summary["created"] == 2
    assert _count(owner_engine, t.org_id) == 2
    conn = _conn(owner_engine, t.org_id)
    assert conn is not None and conn.last_sync_at is not None

    # The candidate list shows the Zoho employee ID; the preview now shows "already imported".
    listed = {c["email"]: c for c in hr.get("/api/v1/candidates").json()["items"]}
    zoho = listed["synthetic.employee1@example.com"]["zoho"]
    assert zoho["external_employee_id"] == "ZP-1001" and zoho["last_result"] == "CREATED"
    detail = hr.get(f"/api/v1/candidates/{item['candidate']['id']}").json()
    assert detail["external_links"][0]["provider"] == "ZOHO_PEOPLE"
    preview = hr.post(
        f"{API}/employees/preview", json={"start": 1, "limit": 50}, headers=csrf_headers(hr)
    ).json()
    assert [i["action"] for i in preview["items"]] == ["UPDATE", "UPDATE", "CREATE"]
    assert preview["items"][0]["existing_candidate"]["match"] == "ZOHO_ID"
    assert preview["summary"]["already_linked"] == 2

    # Audit: who did what, with codes and field names only - no personal data.
    created = [d for a, d in _candidate_audit(owner_engine, t.org_id) if a == "candidate.created"]
    assert len(created) == 2 and {d["source"] for d in created} == {"ZOHO_PEOPLE"}
    imported = [
        d for a, _, d in _actions(owner_engine, t.org_id) if a == "integration.employees_imported"
    ]
    assert imported[0]["created"] == 2
    dumped = json.dumps(created + imported)
    assert "example.com" not in dumped and "Synthetic Employee" not in dumped
    assert "ZP-100" not in json.dumps(imported)


def test_import_from_a_search_result(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(n) for n in range(1, 4)]
    hr = _setup(zclient, t)
    r = _import(hr, ["ZP-1003"], search_by="employee_id", search="ZP-1003")
    assert _results(r) == {"ZP-1003": "CREATED"}
    assert _count(owner_engine, t.org_id) == 1


def test_reimport_never_duplicates_and_updates_allowed_fields(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    hr = _setup(zclient, t)
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "CREATED"}
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "UNCHANGED"}
    assert _count(owner_engine, t.org_id) == 1

    # Zoho changed the designation and the email. The designation is updated; the email (the
    # candidate's portal sign-in) is never changed by an import, and no new candidate appears.
    fake.employees = [
        synthetic_employee(1, Designation="Senior Engineer", EmailID="renamed@example.com")
    ]
    r = _import(hr, ["ZP-1001"])
    assert _results(r) == {"ZP-1001": "UPDATED"}
    item = r.json()["items"][0]
    assert item["changed_fields"] == ["position"]
    assert any("email is not changed" in msg for msg in item["messages"])
    assert _count(owner_engine, t.org_id) == 1
    with Session(owner_engine) as db:
        stmt = select(Candidate).where(Candidate.organization_id == t.org_id)
        cand = db.execute(stmt).scalar_one()
        assert cand.position == "Senior Engineer"
        assert cand.email == "synthetic.employee1@example.com"
        link = db.execute(
            select(ExternalCandidateMapping).where(
                ExternalCandidateMapping.organization_id == t.org_id
            )
        ).scalar_one()
        assert link.last_result == "UPDATED" and link.link_method == "CREATED"

    # An empty value in Zoho never blanks a VerifyAI field.
    fake.employees = [synthetic_employee(1, Department="", Designation="Senior Engineer")]
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "UNCHANGED"}

    updates = [
        d
        for a, d in _candidate_audit(owner_engine, t.org_id)
        if a == "candidate.updated_from_integration"
    ]
    assert [d["fields"] for d in updates] == [["position"]]


def test_same_email_is_linked_only_after_confirmation(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    hr = _setup(zclient, t)
    manual = _manual_candidate(hr, "Synthetic.Employee1@example.com")

    r = _import(hr, ["ZP-1001"])
    assert _results(r) == {"ZP-1001": "SKIPPED"}
    assert "Confirm linking" in r.json()["items"][0]["messages"][0]
    assert r.json()["items"][0]["candidate"]["candidate_code"] == manual["candidate_code"]
    with Session(owner_engine) as db:
        log = db.execute(
            select(IntegrationSyncLog).where(
                IntegrationSyncLog.organization_id == t.org_id,
                IntegrationSyncLog.kind == "EMPLOYEE_IMPORT",
            )
        ).scalar_one()
        assert log.status == "PARTIAL"

    r = _import(hr, ["ZP-1001"], confirm_email_links=True)
    assert _results(r) == {"ZP-1001": "LINKED"}
    item = r.json()["items"][0]
    assert item["candidate"]["id"] == manual["id"]
    assert "position" in item["changed_fields"]
    assert _count(owner_engine, t.org_id) == 1  # linked, not duplicated
    with Session(owner_engine) as db:
        link = db.execute(
            select(ExternalCandidateMapping).where(
                ExternalCandidateMapping.organization_id == t.org_id
            )
        ).scalar_one()
        assert link.link_method == "LINKED_BY_EMAIL" and str(link.candidate_id) == manual["id"]
    actions = [a for a, _ in _candidate_audit(owner_engine, t.org_id)]
    assert "integration.candidate_linked" in actions
    assert "candidate.updated_from_integration" in actions
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "UNCHANGED"}


def test_rows_that_cannot_be_imported_are_skipped(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [
        synthetic_employee(1),
        synthetic_employee(2, EmailID="not-an-email"),
        synthetic_employee(3, Mobile="call reception", Dateofjoining="01-Jan-1990"),
    ]
    hr = _setup(zclient, t)
    r = _import(hr, ["ZP-1001", "ZP-1002", "ZP-1003", "ZP-9999"])
    assert _results(r) == {
        "ZP-1001": "CREATED",
        "ZP-1002": "SKIPPED",
        "ZP-1003": "CREATED",
        "ZP-9999": "NOT_FOUND",
    }
    items = {i["external_employee_id"]: i for i in r.json()["items"]}
    assert items["ZP-1002"]["messages"] == ["Email is not a valid address."]
    assert "Refresh the preview" in items["ZP-9999"]["messages"][0]
    # Unusable optional values are left out, with a message - never guessed.
    assert "phone" not in items["ZP-1003"]["changed_fields"]
    assert "expected_joining_date" not in items["ZP-1003"]["changed_fields"]
    assert len(items["ZP-1003"]["messages"]) == 2
    assert _count(owner_engine, t.org_id) == 2

    # A Zoho employee whose email belongs to a candidate already linked to another employee.
    fake.employees = [
        synthetic_employee(1, EmailID="moved@example.com"),
        synthetic_employee(4, EmailID="synthetic.employee1@example.com"),
    ]
    r = _import(hr, ["ZP-1004"], confirm_email_links=True)
    assert _results(r) == {"ZP-1004": "SKIPPED"}
    assert "already linked to another Zoho employee" in r.json()["items"][0]["messages"][0]
    assert _count(owner_engine, t.org_id) == 2


def test_import_needs_permission_connection_and_valid_input(
    zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    hr = login(zclient(), t.email("HR_RECRUITER"))
    r = _import(hr, ["ZP-1001"])
    assert r.status_code == 409 and r.json()["reason"] == "not_connected"
    _setup(zclient, t)
    for role in ("BGV_ANALYST", "AUDITOR"):
        assert _import(login(zclient(), t.email(role)), ["ZP-1001"]).status_code == 403
    assert _import(hr, []).status_code == 422
    assert _import(hr, ["x" * 101]).status_code == 422
    assert _import(hr, ["ZP-1001"] * 201).status_code == 422


def test_zoho_failure_during_import_creates_nothing(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    hr = _setup(zclient, t)
    fake.people_status = 503
    r = _import(hr, ["ZP-1001"])
    assert r.status_code == 422 and r.json()["reason"] == "unavailable"
    assert _count(owner_engine, t.org_id) == 0
    with Session(owner_engine) as db:
        log = db.execute(
            select(IntegrationSyncLog).where(
                IntegrationSyncLog.organization_id == t.org_id,
                IntegrationSyncLog.kind == "EMPLOYEE_IMPORT",
            )
        ).scalar_one()
        assert log.status == "FAILED" and log.error_code == "unavailable"
    failed = [(a, o) for a, o, _ in _actions(owner_engine, t.org_id) if "imported" in a]
    assert failed == [("integration.employees_imported", "FAILURE")]


def test_links_are_unique_isolated_and_cannot_be_rewritten(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any, app_engine: Any
) -> None:
    a = make_tenant(("ADMIN", "HR_RECRUITER"))
    b = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    # The same Zoho employee ID in two organisations: each gets its own candidate.
    assert _results(_import(_setup(zclient, a), ["ZP-1001"])) == {"ZP-1001": "CREATED"}
    fake.good_codes.add("good-code")  # Zoho consent codes are single use
    assert _results(_import(_setup(zclient, b), ["ZP-1001"])) == {"ZP-1001": "CREATED"}

    with Session(app_engine) as db:
        db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(a.org_id)})
        visible = db.execute(text("SELECT organization_id FROM external_candidate_mappings")).all()
        assert [str(r[0]) for r in visible] == [str(a.org_id)]
        db.rollback()
    for stmt in (
        "UPDATE external_candidate_mappings SET candidate_id = candidate_id",
        "UPDATE external_candidate_mappings SET external_employee_id = 'ZP-2'",
        "DELETE FROM external_candidate_mappings",
    ):
        with Session(app_engine) as db:
            db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(a.org_id)})
            with pytest.raises(DBAPIError):
                db.execute(text(stmt))
            db.rollback()

    # The database itself refuses a second link for the same Zoho employee ID.
    with Session(owner_engine) as db:
        link = db.execute(
            select(ExternalCandidateMapping).where(
                ExternalCandidateMapping.organization_id == a.org_id
            )
        ).scalar_one()
        other = Candidate(
            organization_id=a.org_id, candidate_code="CAND-99999",
            full_name="Synthetic Other", email="synthetic.other@example.com",
        )  # fmt: skip
        db.add(other)
        db.flush()
        db.add(
            ExternalCandidateMapping(
                organization_id=a.org_id, candidate_id=other.id, provider="ZOHO_PEOPLE",
                external_employee_id="ZP-1001", link_method="CREATED", last_result="CREATED",
                last_synced_at=link.last_synced_at,
            )
        )  # fmt: skip
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
