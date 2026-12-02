"""Zoho People integration, Milestone 12: audit, security and testing.

* One end-to-end journey (connect -> mapping -> webhook import -> case -> status sync -> webhook
  update) against the fake Zoho, then a sweep of logs, audit details, integration tables and
  API responses for OAuth tokens, the client secret, the webhook secret and personal data.
* The audit hash chain still verifies afterwards.
* A complete role x endpoint permission matrix (new endpoints must be added to it).
* Every Zoho endpoint commits before it answers.
* Control characters from Zoho cannot break an import.
Synthetic data only; no live Zoho account."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_cases import new_case
from tests.integration.test_zoho_connection import _connect_oauth
from tests.integration.test_zoho_employee_import import _import, _results
from tests.zoho_fake import ZOHO_SETTINGS, FakeZoho, synthetic_employee
from verifyai.core.config import Settings
from verifyai.db.session import get_db
from verifyai.main import create_app
from verifyai.modules.cases.models import Candidate
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations.router import commit_before_response, webhook_router
from verifyai.modules.integrations.router import router as zoho_router

pytestmark = pytest.mark.integration

API = "/api/v1/integrations/zoho"
HOOK_HEADER = "X-VerifyAI-Webhook-Token"
STATUS_FIELDS = {
    "bgv_case_id": "BGV_Case_ID",
    "bgv_status": "BGV_Status",
    "review_status": "BGV_Review_Status",
    "completed_date": "BGV_Completed_Date",
}
TABLES = (
    "integration_connections", "integration_sync_logs", "integration_field_mappings",
    "external_candidate_mappings", "integration_status_mappings", "integration_status_pushes",
    "integration_webhook_keys", "integration_webhook_events",
)  # fmt: skip


@pytest.fixture
def zapp(settings: Settings, fake: FakeZoho) -> FastAPI:
    """Connected with read and update scopes, as status sync needs."""
    scopes = "ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE"
    app = create_app(settings.model_copy(update={**ZOHO_SETTINGS, "zoho_scopes": scopes}))
    app.state.zoho_transport = fake.transport
    return app


def _ok(r: Any, status: int = 200) -> Any:
    assert r.status_code == status, r.text
    return r.json()


def test_end_to_end_journey_keeps_secrets_and_personal_data_out(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    caplog.set_level(logging.DEBUG)
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    employee = synthetic_employee(1)
    fake.employees = [employee]
    admin = login(zclient(), t.email("ADMIN"))
    hr = login(zclient(), t.email("HR_RECRUITER"))
    anon = zclient()

    # 1. Connect (OAuth) and test; 2. configure both mappings.
    assert _connect_oauth(admin)[0].status_code == 200
    assert _ok(admin.post(f"{API}/test", headers=csrf_headers(admin)))["ok"] is True
    mapping = {"fields": m.DEFAULT_FIELDS, "date_format": m.DEFAULT_DATE_FORMAT}
    _ok(admin.put(f"{API}/field-mapping", headers=csrf_headers(admin), json=mapping))
    _ok(admin.put(f"{API}/status-mapping", headers=csrf_headers(admin),
                  json={"fields": STATUS_FIELDS, "date_format": "yyyy-MM-dd"}))  # fmt: skip
    # 3. Webhook creates the candidate; 4. HR previews/imports (no duplicate); 5. HR opens a case.
    secret = _ok(admin.post(f"{API}/webhook-key", headers=csrf_headers(admin)))["token"]
    r = anon.post(f"{API}/webhook", data={"employee_id": "ZP-1001", "event": "employee.created"},
                  headers={HOOK_HEADER: secret})  # fmt: skip
    assert _ok(r)["result"] == "CREATED"
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "UNCHANGED"}
    candidate_id = _ok(hr.get("/api/v1/candidates")).get("items", [{}])[0]["id"]
    case = _ok(new_case(hr, candidate_id), 201)
    # 6. Status sync for the case, then a webhook update and a bulk sync.
    _ok(hr.post(f"{API}/cases/{case['id']}/status/sync", json={}, headers=csrf_headers(hr)))
    fake.employees = [synthetic_employee(1, Designation="Senior Engineer")]
    r = anon.post(f"{API}/webhook", json={"employee_id": "ZP-1001", "event_id": "e-2"},
                  headers={HOOK_HEADER: secret})  # fmt: skip
    assert _ok(r)["result"] == "UPDATED"
    _ok(admin.post(f"{API}/status-sync", json={}, headers=csrf_headers(admin)))
    assert len(fake.updates) == 1  # the update changed no status value: nothing re-sent

    # Exactly one candidate, linked once.
    with Session(owner_engine) as db:
        cands = db.execute(select(Candidate).where(Candidate.organization_id == t.org_id)).all()
    assert len(cands) == 1

    secrets_ = [*fake.issued, "synthetic-client-secret", secret]
    personal = [employee["EmailID"], employee["Mobile"], "Synthetic Employee 1"]
    assert fake.issued, "the fake should have issued tokens"

    # Logs: no secret and no personal data in any record (message or structured extras).
    logged = "\n".join(
        f"{rec.getMessage()} {json.dumps(vars(rec), default=str)}" for rec in caplog.records
    )
    for value in [*secrets_, *personal]:
        assert value not in logged, f"logged: {value[:12]}…"

    with Session(owner_engine) as db:
        audit_text = " ".join(
            db.execute(
                text("SELECT details::text FROM audit_logs WHERE organization_id = :o"),
                {"o": t.org_id},
            ).scalars()
        )
        tables_text = " ".join(
            " ".join(
                db.execute(
                    text(f"SELECT t::text FROM {table} t WHERE organization_id = :o"),
                    {"o": t.org_id},
                ).scalars()
            )
            for table in TABLES
        )
    # Audit details: codes and field names only.
    for value in [*secrets_, *personal]:
        assert value not in audit_text, f"audited: {value[:12]}…"
    # Integration tables: no secret in clear; no personal data (the candidate table holds it).
    for value in [*secrets_, *personal]:
        assert value not in tables_text, f"stored: {value[:12]}…"

    # API responses of the integration pages: no secrets, no personal data.
    pages = [
        admin.get(API), admin.get(f"{API}/history"), admin.get(f"{API}/webhook-settings"),
        admin.get(f"{API}/webhook-events"), admin.get(f"{API}/status-mapping"),
        hr.get(f"{API}/cases/{case['id']}/status"),
    ]  # fmt: skip
    for page in pages:
        body = _ok(page)
        for value in [*secrets_, *personal]:
            assert value not in json.dumps(body), f"{page.url}: {value[:12]}…"

    # Every Zoho action left an audit record, and the hash chain is intact.
    with Session(owner_engine) as db:
        actions = set(
            db.execute(
                text("SELECT action FROM audit_logs WHERE organization_id = :o"), {"o": t.org_id}
            ).scalars()
        )
    for action in ("integration.connected", "integration.tested", "integration.mapping_updated",
                   "integration.status_mapping_updated", "integration.webhook_key_issued",
                   "integration.webhook_received", "candidate.created",
                   "integration.employees_imported", "case.created",
                   "integration.status_pushed", "candidate.updated_from_integration",
                   "integration.status_sync_run"):  # fmt: skip
        assert action in actions, action
    chain = _ok(admin.get("/api/v1/audit-logs/verify"))
    assert chain["valid"] is True and chain["checked"] > 0


# --- permission matrix ---------------------------------------------------------------------

READ, MANAGE, IMPORT, SYNC = "read", "manage", "import", "sync"
ALLOWED = {
    READ: {"ADMIN", "AUDITOR"},
    MANAGE: {"ADMIN"},
    IMPORT: {"ADMIN", "HR_RECRUITER"},
    SYNC: {"ADMIN", "HR_RECRUITER"},
}
CASE = "/cases/{case_id}"
MATRIX: dict[tuple[str, str], tuple[str, Any]] = {
    ("GET", ""): (READ, None),
    ("POST", "/connect"): (MANAGE, {"method": "oauth"}),
    ("POST", "/callback"): (MANAGE, {"state": "s" * 20}),
    ("POST", "/test"): (MANAGE, None),
    ("POST", "/disconnect"): (MANAGE, None),
    ("GET", "/history"): (READ, None),
    ("GET", "/field-mapping"): (READ, None),
    ("PUT", "/field-mapping"): (MANAGE, {"fields": m.DEFAULT_FIELDS, "date_format": "dd-MMM-yyyy"}),
    ("POST", "/fields"): (MANAGE, None),
    ("POST", "/employees/preview"): (IMPORT, {}),
    ("POST", "/employees/import"): (IMPORT, {"employee_ids": ["ZP-1"]}),
    ("GET", "/status-mapping"): (READ, None),
    ("PUT", "/status-mapping"): (MANAGE, {"fields": STATUS_FIELDS, "date_format": "yyyy-MM-dd"}),
    ("POST", "/status-sync"): (MANAGE, {}),
    ("GET", f"{CASE}/status"): (SYNC, None),
    ("POST", f"{CASE}/status/sync"): (SYNC, {}),
    ("GET", "/webhook-settings"): (READ, None),
    ("POST", "/webhook-key"): (MANAGE, None),
    ("POST", "/webhook-key/revoke"): (MANAGE, None),
    ("GET", "/webhook-events"): (READ, None),
}
PUBLIC = {("POST", "/webhook")}


def test_every_zoho_endpoint_is_in_the_permission_matrix(zapp: FastAPI) -> None:
    paths: dict[str, dict[str, Any]] = zapp.openapi()["paths"]
    routes = {
        (method.upper(), path.removeprefix(API))
        for path, ops in paths.items()
        if path.startswith(API)
        for method in ops
    }
    assert routes == set(MATRIX) | PUBLIC


@pytest.mark.parametrize("role", ["ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"])
def test_permission_matrix(zclient: Any, make_tenant: Any, role: str) -> None:
    t = make_tenant((role,))
    c = login(zclient(), t.email(role))
    case_id = str(uuid.uuid4())
    failures = []
    for (method, path), (perm, body) in MATRIX.items():
        url = API + path.replace("{case_id}", case_id)
        kw: dict[str, Any] = {"headers": csrf_headers(c)}
        if body is not None:
            kw["json"] = body
        r = c.request(method, url, **kw)
        allowed = role in ALLOWED[perm]
        if allowed and (r.status_code in (401, 403) or r.status_code >= 500):
            failures.append(f"{role} {method} {path}: {r.status_code} (should be allowed)")
        if not allowed and r.status_code != 403:
            failures.append(f"{role} {method} {path}: {r.status_code} (should be 403)")
    assert not failures, failures


def test_unauthenticated_and_csrf(zclient: Any, make_tenant: Any) -> None:
    anon = zclient()
    for (method, path), (_, body) in MATRIX.items():
        r = anon.request(method, API + path.replace("{case_id}", str(uuid.uuid4())), json=body)
        assert r.status_code == 401, f"{method} {path}"
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    for (method, path), (_, body) in MATRIX.items():
        if method == "GET":
            continue
        r = admin.request(method, API + path.replace("{case_id}", str(uuid.uuid4())), json=body)
        assert r.status_code == 403, f"{method} {path} without CSRF -> {r.status_code}"


def test_every_zoho_endpoint_commits_before_answering(zapp: FastAPI) -> None:
    """Every Zoho route commits its (single, shared) session before the response is sent:
    FastAPI's default runs get_db's commit afterwards, so Zoho could be told "done" for a change
    that is then lost."""
    alias = [r for r in zapp.routes if isinstance(r, APIRoute)
             and r.path == "/api/integrations/zoho/webhook"]  # fmt: skip
    routes = [r for r in [*zoho_router.routes, *webhook_router.routes, *alias]
              if isinstance(r, APIRoute)]  # fmt: skip
    assert len(alias) == 1 and len(routes) == len(MATRIX) + len(PUBLIC) + 1

    def deps(dependant: Any) -> list[Any]:
        found = list(dependant.dependencies)
        for d in dependant.dependencies:
            found += deps(d)
        return found

    for route in routes:
        found = deps(route.dependant)
        commits = [d for d in found if d.call is commit_before_response]
        assert commits and all(d.scope == "function" for d in commits), route.path
        # One session per request: no route opens a second, differently scoped one.
        assert {d.scope for d in found if d.call is get_db} == {None}, route.path


def test_control_characters_from_zoho_are_dropped(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [
        synthetic_employee(1, FirstName="Syn\x00thetic", Designation="Lead\x07 Engineer\x00")
    ]
    admin = login(zclient(), t.email("ADMIN"))
    assert _connect_oauth(admin)[0].status_code == 200
    hr = login(zclient(), t.email("HR_RECRUITER"))
    assert _results(_import(hr, ["ZP-1001"])) == {"ZP-1001": "CREATED"}
    with Session(owner_engine) as db:
        [cand] = db.execute(
            select(Candidate).where(Candidate.organization_id == t.org_id)
        ).scalars()
    assert cand.full_name == "Synthetic Employee 1" and cand.position == "Lead Engineer"
