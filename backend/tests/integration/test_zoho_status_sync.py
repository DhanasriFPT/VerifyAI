"""Zoho People integration, Milestone 10: send a case's preliminary BGV status to Zoho.

Fake Zoho (httpx.MockTransport), synthetic data only. Checks: what is sent (and that nothing
else is), the status labels, idempotency, configuration gates, failures, authorisation,
tenant isolation and the write-once history."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_analyst_review import note
from tests.integration.test_candidate_portal import audit_rows, sql_fails
from tests.integration.test_cases import new_case, post
from tests.integration.test_human_review import compared, disc, resolve, workspace
from tests.integration.test_human_review import post as review_post
from tests.integration.test_zoho_connection import _connect_oauth
from tests.integration.test_zoho_employee_import import _import, _results
from tests.zoho_fake import ZOHO_SETTINGS, FakeZoho, synthetic_employee
from verifyai.core.config import Settings
from verifyai.main import create_app
from verifyai.modules.integrations.models import (
    ExternalCandidateMapping,
    IntegrationStatusPush,
    IntegrationSyncLog,
)
from verifyai.modules.integrations.status_sync import RESULT_TYPE

pytestmark = pytest.mark.integration

case_ready = _intelligence.case_ready  # shared fixture: a submitted, analysed case

API = "/api/v1/integrations/zoho"
READ_UPDATE = "ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE"
FIELDS = {
    "bgv_case_id": "BGV_Case_ID",
    "bgv_status": "BGV_Status",
    "review_status": "BGV_Review_Status",
    "completed_date": "BGV_Completed_Date",
    "result_type": "BGV_Result_Type",
}
MAPPING = {"fields": FIELDS, "date_format": "yyyy-MM-dd"}


@pytest.fixture
def scopes() -> str:
    return READ_UPDATE


@pytest.fixture
def zapp(settings: Settings, fake: FakeZoho, scopes: str) -> FastAPI:
    """As the shared fixture, but the connection is granted ``scopes``."""
    app = create_app(settings.model_copy(update={**ZOHO_SETTINGS, "zoho_scopes": scopes}))
    app.state.zoho_transport = fake.transport
    return app


def put(c: Any, path: str, body: Any) -> Any:
    return c.put(f"{API}{path}", json=body, headers=csrf_headers(c))


def zpost(c: Any, path: str, body: Any = None) -> Any:
    return c.post(f"{API}{path}", json=body or {}, headers=csrf_headers(c))


def _admin(zclient: Any, tenant: Any, *, mapping: bool = True) -> Any:
    admin = login(zclient(), tenant.email("ADMIN"))
    r, _ = _connect_oauth(admin)
    assert r.status_code == 200, r.text
    if mapping:
        r = put(admin, "/status-mapping", MAPPING)
        assert r.status_code == 200, r.text
    return admin


def _imported_case(zclient: Any, tenant: Any, employee_id: str = "ZP-1001") -> tuple[Any, dict]:
    hr = login(zclient(), tenant.email("HR_RECRUITER"))
    r = _import(hr, [employee_id])
    assert _results(r) in ({employee_id: "CREATED"}, {employee_id: "UNCHANGED"})
    candidate_id = r.json()["items"][0]["candidate"]["id"]
    r = new_case(hr, candidate_id)
    assert r.status_code == 201, r.text
    return hr, r.json()


def _status(c: Any, case_id: str) -> dict[str, Any]:
    r = c.get(f"{API}/cases/{case_id}/status")
    assert r.status_code == 200, r.text
    return r.json()


def _values(view: dict[str, Any]) -> dict[str, str]:
    return {v["key"]: v["value"] for v in view["values"]}


def _pushes(owner_engine: Any, case_id: str) -> list[IntegrationStatusPush]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(IntegrationStatusPush)
                .where(IntegrationStatusPush.case_id == case_id)
                .order_by(IntegrationStatusPush.created_at)
            ).scalars()
        )


def test_status_mapping_is_admin_only_validated_and_versioned(
    zclient: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "AUDITOR"))
    admin = _admin(zclient, t, mapping=False)
    view = admin.get(f"{API}/status-mapping").json()
    assert view["version_no"] is None and view["fields"] == {}  # nothing assumed
    assert [x["key"] for x in view["targets"]] == list(FIELDS)
    assert view["result_type"] == RESULT_TYPE == "AI-Assisted Preliminary BGV Result"

    missing = {k: v for k, v in FIELDS.items() if k != "review_status"}
    assert put(admin, "/status-mapping", {**MAPPING, "fields": missing}).status_code == 422
    same = {**FIELDS, "review_status": "BGV_Status"}
    r = put(admin, "/status-mapping", {**MAPPING, "fields": same})
    assert r.status_code == 422 and "own Zoho field" in r.text
    bad = {**FIELDS, "bgv_status": "Status<script>"}
    assert put(admin, "/status-mapping", {**MAPPING, "fields": bad}).status_code == 422
    assert put(admin, "/status-mapping", {**MAPPING, "date_format": "%Y"}).status_code == 422
    unknown = {**FIELDS, "ocr_text": "Notes"}
    assert put(admin, "/status-mapping", {**MAPPING, "fields": unknown}).status_code == 422

    hr = login(zclient(), t.email("HR_RECRUITER"))
    assert put(hr, "/status-mapping", MAPPING).status_code == 403
    r = put(admin, "/status-mapping", MAPPING)
    assert r.status_code == 200 and r.json()["version_no"] == 1
    assert r.json()["form_name"] == "employee"
    assert put(admin, "/status-mapping", MAPPING).json()["version_no"] == 1  # unchanged
    optional_off = {k: v for k, v in FIELDS.items() if k != "result_type"}
    assert (
        put(admin, "/status-mapping", {**MAPPING, "fields": optional_off}).json()["version_no"] == 2
    )
    auditor = login(zclient(), t.email("AUDITOR"))
    assert auditor.get(f"{API}/status-mapping").json()["version_no"] == 2
    assert put(auditor, "/status-mapping", MAPPING).status_code == 403
    with Session(owner_engine) as db:
        rows = db.execute(
            select(IntegrationSyncLog).where(IntegrationSyncLog.organization_id == t.org_id)
        ).scalars()
        assert all(r.kind != "STATUS_PUSH" for r in rows)  # saving a mapping sends nothing


def test_hr_sends_the_case_status_once_and_only_the_status(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    _admin(zclient, t)
    hr, case = _imported_case(zclient, t)

    view = _status(hr, case["id"])
    assert view["state"] == "READY" and view["can_sync"] is True
    assert view["external_employee_id"] == "ZP-1001" and view["last_push"] is None
    assert _values(view) == {
        "bgv_case_id": case["case_reference"], "bgv_status": "PENDING",
        "review_status": "NOT_STARTED", "completed_date": "", "result_type": RESULT_TYPE,
    }  # fmt: skip
    assert fake.updates == []  # looking sends nothing

    r = zpost(hr, f"/cases/{case['id']}/status/sync")
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "UP_TO_DATE" and r.json()["last_push"]["result"] == "SENT"
    [(form, record_id, data)] = fake.updates
    assert form == "employee" and record_id == "900001"  # the imported employee's record
    # Exactly the mapped status fields - no documents, OCR text, AI output or evidence.
    assert data == {
        "BGV_Case_ID": case["case_reference"], "BGV_Status": "PENDING",
        "BGV_Review_Status": "NOT_STARTED", "BGV_Completed_Date": "",
        "BGV_Result_Type": RESULT_TYPE,
    }  # fmt: skip
    body = fake.calls("/api/forms/json/employee/updateRecord")[-1].content.decode()
    assert "Synthetic" not in body and "example.com" not in body  # no candidate data
    assert "1000.at." not in body  # the token travels only in the Authorization header

    # Idempotent: unchanged values are not sent again unless HR forces a resend.
    r = zpost(hr, f"/cases/{case['id']}/status/sync")
    assert r.status_code == 200 and len(fake.updates) == 1
    r = zpost(hr, f"/cases/{case['id']}/status/sync", {"force": True})
    assert r.status_code == 200 and len(fake.updates) == 2
    pushes = _pushes(owner_engine, case["id"])
    assert [p.result for p in pushes] == ["SENT", "SENT"]
    assert pushes[0].values_sha256 == pushes[1].values_sha256
    assert set(pushes[0].values) == set(FIELDS)

    rows = [
        a for a in audit_rows(owner_engine, case["id"]) if a.action == "integration.status_pushed"
    ]
    assert len(rows) == 2 and rows[0].details["bgv_status"] == "PENDING"
    assert rows[0].details["sent_values"] == sorted(FIELDS)
    assert fake.issued and not any(tok in str(a.details) for a in rows for tok in fake.issued)

    # A cancelled case is not sent; the candidate's newer case is the one Zoho gets.
    r = post(hr, f"/api/v1/cases/{case['id']}/cancel", {"reason": "Synthetic test cancel"})
    assert r.status_code == 200, r.text
    assert _status(hr, case["id"])["state"] == "CANCELLED"
    assert zpost(hr, f"/cases/{case['id']}/status/sync").status_code == 409
    second = new_case(hr, case["candidate"]["id"]).json()
    third = new_case(hr, case["candidate"]["id"]).json()
    assert _status(hr, second["id"])["state"] == "SUPERSEDED"
    assert zpost(hr, f"/cases/{second['id']}/status/sync").status_code == 409
    assert _status(hr, third["id"])["state"] == "READY"
    assert len(fake.updates) == 2


def test_manual_candidates_are_not_linked(zclient: Any, make_tenant: Any, fake: FakeZoho) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    _admin(zclient, t)
    hr = login(zclient(), t.email("HR_RECRUITER"))
    r = hr.post("/api/v1/candidates", json={"full_name": "Manually Added",
                "email": "manual.status@example.com", "position": "Tester"},
                headers=csrf_headers(hr))  # fmt: skip
    case = new_case(hr, r.json()["id"]).json()
    view = _status(hr, case["id"])
    assert view["state"] == "NOT_LINKED" and view["can_sync"] is False and view["values"] == []
    assert zpost(hr, f"/cases/{case['id']}/status/sync").status_code == 409
    assert fake.updates == []


@pytest.mark.parametrize("scopes", ["ZOHOPEOPLE.forms.READ"])
def test_read_only_connection_and_missing_mapping_are_refused(
    zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    admin = _admin(zclient, t, mapping=False)
    hr, case = _imported_case(zclient, t)
    view = _status(hr, case["id"])
    assert view["state"] == "SCOPE_MISSING" and "ZOHOPEOPLE.forms.UPDATE" in view["message"]
    r = zpost(hr, f"/cases/{case['id']}/status/sync")
    assert r.status_code == 409 and r.json()["reason"] == "scope_missing"
    r = zpost(admin, "/status-sync")
    assert r.status_code == 409
    assert fake.updates == [] and fake.calls("/api/forms/json/employee/updateRecord") == []


def test_mapping_is_required_before_anything_is_sent(
    zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    admin = _admin(zclient, t, mapping=False)
    hr, case = _imported_case(zclient, t)
    view = _status(hr, case["id"])
    assert view["state"] == "MAPPING_REQUIRED" and view["can_sync"] is False
    assert [v["zoho_field"] for v in view["values"]] == [None] * 4  # preview of what is sent
    assert zpost(hr, f"/cases/{case['id']}/status/sync").status_code == 409
    assert zpost(admin, "/status-sync").status_code == 409
    assert fake.updates == []


def test_review_and_completed_statuses_reach_zoho(
    case_ready: Any, make_client: Any, zclient: Any, fake: FakeZoho,
    owner_engine: Any,
) -> None:  # fmt: skip
    ctx, analyst, cid = compared(case_ready, make_client)
    t = ctx["tenant"]
    candidate_id = analyst.get(f"/api/v1/cases/{cid}").json()["candidate"]["id"]
    # Link the candidate to a (fake) Zoho employee, as an import would.
    fake.employees = [synthetic_employee(7)]
    with Session(owner_engine) as db:
        db.add(ExternalCandidateMapping(
            organization_id=t.org_id, candidate_id=candidate_id, provider="ZOHO_PEOPLE",
            external_employee_id="ZP-1007", external_record_id=None, link_method="CREATED",
            last_result="CREATED", last_synced_at=datetime.now(UTC),
        ))  # fmt: skip
        db.commit()
    admin = _admin(zclient, t)
    hr = login(zclient(), t.email("HR_RECRUITER"))

    view = _status(hr, cid)
    assert (_values(view)["bgv_status"], _values(view)["review_status"]) == (
        "REVIEW_REQUIRED", "IN_REVIEW",
    )  # fmt: skip
    review = workspace(analyst, cid)
    designation = disc(review, "DESIGNATION_MISMATCH")["id"]
    institution = disc(review, "INSTITUTION_MISMATCH")["id"]
    assert note(analyst, cid, designation, "ESCALATION",
                "Dates overlap with another employment record.").status_code == 201  # fmt: skip
    assert _values(_status(hr, cid))["review_status"] == "ESCALATED"

    # The bulk run sends the escalated state; the record ID is looked up once by employee ID.
    r = zpost(admin, "/status-sync")
    assert r.status_code == 200, r.text
    assert r.json()["summary"] == {"checked": 1, "sent": 1, "unchanged": 0, "failed": 0,
                                   "remaining": 0}  # fmt: skip
    assert fake.updates[-1][1] == "900007"
    assert fake.updates[-1][2]["BGV_Review_Status"] == "ESCALATED"
    with Session(owner_engine) as db:
        link = db.execute(
            select(ExternalCandidateMapping).where(
                ExternalCandidateMapping.candidate_id == candidate_id
            )
        ).scalar_one()
        assert link.external_record_id == "900007"

    staff_admin = make_client()
    login(staff_admin, t.email("ADMIN"))
    assert resolve(staff_admin, cid, designation, "NO_MATERIAL_DIFFERENCE").status_code == 200
    assert (
        resolve(analyst, cid, institution, "REQUIRES_AUTHORITATIVE_VERIFICATION").status_code == 200
    )
    rep = review_post(analyst, f"/{cid}/report").json()["report"]
    r = review_post(analyst, f"/{cid}/report/{rep['id']}/approve",
                    {"content_sha256": rep["content_sha256"], "confirm": True})  # fmt: skip
    assert r.status_code == 200, r.text

    view = _status(hr, cid)
    assert view["state"] == "READY"
    today = datetime.now(UTC).date().isoformat()
    assert _values(view) == {
        "bgv_case_id": view["case_reference"], "bgv_status": "DISCREPANCY_FOUND",
        "review_status": "COMPLETED", "completed_date": today, "result_type": RESULT_TYPE,
    }  # fmt: skip
    r = zpost(admin, "/status-sync")
    assert r.json()["summary"]["sent"] == 1 and r.json()["items"][0]["bgv_status"] == (
        "DISCREPANCY_FOUND"
    )
    sent = fake.updates[-1][2]
    assert sent["BGV_Completed_Date"] == today and sent["BGV_Result_Type"] == RESULT_TYPE
    assert not {"VERIFIED", "PASSED", "FAILED", "FAKE"} & {str(v).upper() for v in sent.values()}
    # Nothing changed since: the next run sends nothing.
    r = zpost(admin, "/status-sync")
    assert r.json()["summary"] == {"checked": 1, "sent": 0, "unchanged": 1, "failed": 0,
                                   "remaining": 0}  # fmt: skip
    assert "up to date" in r.json()["message"]


def test_zoho_failures_are_recorded_and_stop_a_run(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1), synthetic_employee(2), synthetic_employee(3)]
    admin = _admin(zclient, t)
    hr, c1 = _imported_case(zclient, t, "ZP-1001")
    _imported_case(zclient, t, "ZP-1002")
    _imported_case(zclient, t, "ZP-1003")

    # Zoho refuses the record: the attempt is kept, HR sees Zoho's code, nothing is "sent".
    fake.update_error = (7012, "Invalid record id")
    r = zpost(hr, f"/cases/{c1['id']}/status/sync")
    assert r.status_code == 422 and "7012" in r.json()["detail"]
    [p] = _pushes(owner_engine, c1["id"])
    assert (p.result, p.error_code, p.zoho_code) == ("FAILED", "zoho_error", 7012)
    view = _status(hr, c1["id"])
    assert view["state"] == "READY" and view["last_push"]["result"] == "FAILED"

    # Rate limited: the run stops after the first refusal and reports what is left.
    fake.update_error, fake.update_status = None, 429
    r = zpost(admin, "/status-sync")
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["stopped_early"] is True
    assert run["summary"] == {"checked": 3, "sent": 0, "unchanged": 0, "failed": 1,
                              "remaining": 2}  # fmt: skip
    assert "request limit" in run["message"]

    fake.update_status = None
    r = zpost(admin, "/status-sync", {"limit": 2})
    assert r.json()["summary"] == {"checked": 3, "sent": 2, "unchanged": 0, "failed": 0,
                                   "remaining": 1}  # fmt: skip
    r = zpost(admin, "/status-sync")
    assert r.json()["summary"]["sent"] == 1 and r.json()["summary"]["unchanged"] == 2
    assert {u[1] for u in fake.updates} == {"900001", "900002", "900003"}
    with Session(owner_engine) as db:
        logs = (
            db.execute(
                select(IntegrationSyncLog.status).where(
                    IntegrationSyncLog.organization_id == t.org_id,
                    IntegrationSyncLog.kind == "STATUS_PUSH",
                )
            )
            .scalars()
            .all()
        )
    assert sorted(logs) == ["FAILED", "FAILED", "SUCCEEDED", "SUCCEEDED"]


def test_authorization_isolation_and_write_once_history(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    fake.employees = [synthetic_employee(1)]
    _admin(zclient, t)
    hr, case = _imported_case(zclient, t)
    analyst = login(zclient(), t.email("BGV_ANALYST"))
    auditor = login(zclient(), t.email("AUDITOR"))
    for c in (analyst, auditor):
        assert c.get(f"{API}/cases/{case['id']}/status").status_code == 403
        assert zpost(c, f"/cases/{case['id']}/status/sync").status_code == 403
    assert zpost(hr, "/status-sync").status_code == 403  # bulk runs are for administrators
    other = make_tenant(("HR_RECRUITER",))
    outsider = login(zclient(), other.email("HR_RECRUITER"))
    assert outsider.get(f"{API}/cases/{case['id']}/status").status_code == 404
    assert zpost(outsider, f"/cases/{case['id']}/status/sync").status_code == 404
    no_csrf = hr.post(f"{API}/cases/{case['id']}/status/sync", json={})
    assert no_csrf.status_code == 403

    assert zpost(hr, f"/cases/{case['id']}/status/sync").status_code == 200
    sql_fails(owner_engine, "write-once",
              "UPDATE integration_status_pushes SET result = 'FAILED' WHERE case_id = :i",
              {"i": case["id"]})  # fmt: skip
    sql_fails(owner_engine, "write-once",
              "DELETE FROM integration_status_pushes WHERE case_id = :i",
              {"i": case["id"]})  # fmt: skip
