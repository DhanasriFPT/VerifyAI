"""Zoho People integration, Milestone 11: webhooks.

Receive -> Validate -> Duplicate check -> Find employee -> Create/Update candidate -> Audit.
Fake Zoho (httpx.MockTransport), synthetic data only; no live Zoho account is used."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_candidate_portal import sql_fails
from tests.integration.test_zoho_connection import _connect_oauth
from tests.zoho_fake import FakeZoho, synthetic_employee
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.cases.models import Candidate
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations import webhooks
from verifyai.modules.integrations.models import (
    ExternalCandidateMapping,
    IntegrationWebhookEvent,
    IntegrationWebhookKey,
)

pytestmark = pytest.mark.integration

API = "/api/v1/integrations/zoho"
HOOK = f"{API}/webhook"
HEADER = "X-VerifyAI-Webhook-Token"


def _admin(zclient: Any, tenant: Any, *, mapping: bool = True, connect: bool = True) -> Any:
    admin = login(zclient(), tenant.email("ADMIN"))
    if connect:
        assert _connect_oauth(admin)[0].status_code == 200
    if mapping:
        body = {"fields": m.DEFAULT_FIELDS, "date_format": m.DEFAULT_DATE_FORMAT}
        r = admin.put(f"{API}/field-mapping", headers=csrf_headers(admin), json=body)
        assert r.status_code == 200, r.text
    return admin


def _secret(admin: Any) -> str:
    r = admin.post(f"{API}/webhook-key", headers=csrf_headers(admin))
    assert r.status_code == 200, r.text
    return str(r.json()["token"])


def hook(c: Any, token: str | None, data: dict[str, Any] | None = None, *, as_json: bool = False,
         path: str = HOOK, **kw: Any) -> Any:  # fmt: skip
    headers = {HEADER: token} if token else {}
    if as_json:
        return c.post(path, json=data or {}, headers=headers, **kw)
    return c.post(path, data=data or {}, headers=headers, **kw)


def _candidates(owner_engine: Any, org_id: Any) -> list[Candidate]:
    with Session(owner_engine) as db:
        return list(
            db.execute(select(Candidate).where(Candidate.organization_id == org_id)).scalars()
        )


def _events(owner_engine: Any, org_id: Any) -> list[IntegrationWebhookEvent]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(IntegrationWebhookEvent)
                .where(IntegrationWebhookEvent.organization_id == org_id)
                .order_by(IntegrationWebhookEvent.created_at)
            ).scalars()
        )


def _audit(owner_engine: Any, org_id: Any) -> list[AuditLog]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(AuditLog).where(AuditLog.organization_id == org_id).order_by(AuditLog.seq)
            ).scalars()
        )


def test_admin_issues_rotates_and_revokes_the_secret(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER", "AUDITOR"))
    fake.employees = [synthetic_employee(1)]
    admin = _admin(zclient, t)
    settings = admin.get(f"{API}/webhook-settings").json()
    assert settings["key"]["active"] is False and settings["method"] == "POST"
    assert settings["path"] == HOOK and settings["alias_path"] == "/api/integrations/zoho/webhook"
    assert settings["key"]["header_name"] == HEADER
    assert [p["name"] for p in settings["parameters"] if p["required"]] == ["employee_id"]

    first = _secret(admin)
    assert first.startswith("zwh_") and len(first) > 40
    view = admin.get(f"{API}/webhook-settings").json()["key"]
    assert view["active"] is True and view["token_hint"] == first[-4:]
    assert view["created_by_name"]
    with Session(owner_engine) as db:  # only a digest is stored
        [row] = db.execute(
            select(IntegrationWebhookKey).where(IntegrationWebhookKey.organization_id == t.org_id)
        ).scalars()
        assert first.encode() not in row.token_hash and len(row.token_hash) == 32
    assert all(first not in str(a.details) for a in _audit(owner_engine, t.org_id))

    anon = zclient()
    assert hook(anon, first, {"employee_id": "ZP-1001"}).status_code == 200
    second = _secret(admin)  # rotation: the old secret stops working at once
    assert hook(anon, first, {"employee_id": "ZP-1001", "event_id": "r1"}).status_code == 401
    assert hook(anon, second, {"employee_id": "ZP-1001", "event_id": "r2"}).status_code == 200
    r = admin.post(f"{API}/webhook-key/revoke", headers=csrf_headers(admin))
    assert r.status_code == 200 and r.json()["active"] is False
    assert hook(anon, second, {"employee_id": "ZP-1001", "event_id": "r3"}).status_code == 401
    assert admin.post(f"{API}/webhook-key/revoke", headers=csrf_headers(admin)).status_code == 409

    hr = login(zclient(), t.email("HR_RECRUITER"))
    auditor = login(zclient(), t.email("AUDITOR"))
    assert hr.post(f"{API}/webhook-key", headers=csrf_headers(hr)).status_code == 403
    assert hr.get(f"{API}/webhook-events").status_code == 403
    assert auditor.post(f"{API}/webhook-key", headers=csrf_headers(auditor)).status_code == 403
    assert len(auditor.get(f"{API}/webhook-events").json()) == 2
    actions = [a.action for a in _audit(owner_engine, t.org_id)]
    assert actions.count("integration.webhook_key_issued") == 2
    assert "integration.webhook_key_revoked" in actions


def test_webhook_creates_then_updates_a_candidate_without_duplicates(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN",))
    fake.employees = [synthetic_employee(1)]
    admin = _admin(zclient, t)
    token = _secret(admin)
    anon = zclient()

    # Data in the request is ignored: the employee is read again from Zoho People.
    r = hook(anon, token, {"employee_id": "ZP-1001", "event": "employee.created",
                           "FirstName": "Injected", "EmailID": "attacker@example.org"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "processed", "result": "CREATED", "message": "Candidate created."}
    [cand] = _candidates(owner_engine, t.org_id)
    assert cand.full_name == "Synthetic Employee 1"
    assert cand.email == "synthetic.employee1@example.com"
    assert fake.calls("/people/api/forms/employee/getRecords")[-1].url.params["SearchValue"] == (
        "ZP-1001"
    )

    # Zoho or a workflow sends the same request again: a duplicate, nothing changes.
    spoofed = {"employee_id": "ZP-1001", "event": "employee.created",
               "FirstName": "Injected", "EmailID": "attacker@example.org"}  # fmt: skip
    again = hook(anon, token, spoofed)
    assert again.status_code == 200 and again.json()["status"] == "duplicate"

    # A later change with its own event ID updates the candidate - once.
    fake.employees = [synthetic_employee(1, Designation="Senior Engineer")]
    body = {"employee_id": "ZP-1001", "event": "employee.updated", "event_id": "mod-2026-12-01T10"}
    r = hook(anon, token, body, as_json=True)
    assert r.json()["result"] == "UPDATED"
    assert hook(anon, token, body, as_json=True).json()["result"] == "DUPLICATE"
    assert hook(anon, token, body).json()["result"] == "DUPLICATE"  # same event, form-encoded
    [cand] = _candidates(owner_engine, t.org_id)
    assert cand.position == "Senior Engineer"
    with Session(owner_engine) as db:
        links = db.execute(
            select(func.count())
            .select_from(ExternalCandidateMapping)
            .where(ExternalCandidateMapping.organization_id == t.org_id)
        ).scalar_one()
    assert links == 1

    events = _events(owner_engine, t.org_id)
    assert [e.result for e in events] == ["CREATED", "DUPLICATE", "UPDATED", "DUPLICATE",
                                          "DUPLICATE"]  # fmt: skip
    assert events[1].duplicate_of == events[0].id and events[2].key_kind == "EVENT_ID"
    assert events[0].event_type == "employee.created" and events[0].candidate_id == cand.id

    # Audited as the system; no request data, email or secret in the audit trail.
    rows = _audit(owner_engine, t.org_id)
    received = [a for a in rows if a.action == "integration.webhook_received"]
    assert len(received) == 5 and all(a.actor_type == "SYSTEM" and a.actor_id is None
                                      for a in received)  # fmt: skip
    created = next(a for a in rows if a.action == "candidate.created")
    assert created.actor_type == "SYSTEM"
    text_ = str([a.details for a in rows])
    for secret in ("Injected", "attacker@example.org", "example.com", token):
        assert secret not in text_

    # The history shows each handled event; the admin page lists them.
    listed = admin.get(f"{API}/webhook-events").json()
    assert (
        listed[0]["result"] == "DUPLICATE" and listed[-1]["candidate_code"] == cand.candidate_code
    )
    history = admin.get(f"{API}/history").json()
    assert [h["kind"] for h in history].count("WEBHOOK") == 2  # duplicates do no work


def test_identical_requests_are_handled_again_after_the_window(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    t = make_tenant(("ADMIN",))
    fake.employees = [synthetic_employee(1)]
    token = _secret(_admin(zclient, t))
    anon = zclient()
    assert hook(anon, token, {"employee_id": "ZP-1001"}).json()["result"] == "CREATED"
    assert hook(anon, token, {"employee_id": "ZP-1001"}).json()["result"] == "DUPLICATE"
    monkeypatch.setattr(webhooks, "DEDUP_WINDOW", timedelta(0))
    assert hook(anon, token, {"employee_id": "ZP-1001"}).json()["result"] == "UNCHANGED"
    assert len(_candidates(owner_engine, t.org_id)) == 1


def test_invalid_requests_are_refused_and_failures_can_be_redone(
    zclient: Any, zapp: FastAPI, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN",))
    fake.employees = [synthetic_employee(1)]
    admin = _admin(zclient, t, mapping=False)
    token = _secret(admin)
    anon = zclient()

    # Validate: the secret must be in the header; nothing is stored for refused requests.
    assert hook(anon, None, {"employee_id": "ZP-1001"}).status_code == 401
    assert hook(anon, "zwh_" + "x" * 43, {"employee_id": "ZP-1001"}).status_code == 401
    r = anon.post(f"{HOOK}?{HEADER}={token}", data={"employee_id": "ZP-1001"})
    assert r.status_code == 401  # never accepted in the URL
    r = anon.post(HOOK, content=b"<xml/>", headers={HEADER: token, "Content-Type": "text/xml"})
    assert r.status_code == 415
    r = hook(anon, token, {"employee_id": "ZP-1001", "padding": "x" * 20000})
    assert r.status_code == 413
    r = anon.post(HOOK, content=b"[1,2]", headers={HEADER: token,
                                                   "Content-Type": "application/json"})  # fmt: skip
    assert r.status_code == 400
    assert _events(owner_engine, t.org_id) == []

    # Authenticated, but VerifyAI cannot process it: an error status so Zoho lists it as failed.
    r = hook(anon, token, {"event": "employee.updated"})
    assert r.status_code == 422 and r.json()["status"] == "failed"
    r = hook(anon, token, {"employee_id": "ZP-1001"})
    assert r.status_code == 409 and "field mapping" in r.json()["message"]  # mapping not saved
    admin.put(f"{API}/field-mapping", headers=csrf_headers(admin),
              json={"fields": m.DEFAULT_FIELDS, "date_format": m.DEFAULT_DATE_FORMAT})  # fmt: skip
    fake.people_status = 503
    r = hook(anon, token, {"employee_id": "ZP-1001"})
    assert r.status_code == 503 and r.json()["result"] == "FAILED"
    fake.people_status = None
    r = hook(anon, token, {"employee_id": "ZP-1001"})  # Zoho's "redo": a failure is no duplicate
    assert r.status_code == 200 and r.json()["result"] == "CREATED"
    r = hook(anon, token, {"employee_id": "ZP-9999"})
    assert r.status_code == 200 and r.json()["result"] == "NOT_FOUND"
    results = [(e.result, e.error_code) for e in _events(owner_engine, t.org_id)]
    assert results == [
        ("FAILED", "invalid_payload"), ("FAILED", "mapping_required"), ("FAILED", "unavailable"),
        ("CREATED", None), ("NOT_FOUND", None),
    ]  # fmt: skip

    # Disconnected: refused until an administrator connects again.
    admin.post(f"{API}/disconnect", headers=csrf_headers(admin))
    r = hook(anon, token, {"employee_id": "ZP-1001", "event_id": "after-disconnect"})
    assert r.status_code == 503 and "not connected" in r.json()["message"]

    # Rate limit per source IP.
    zapp.state.zoho_webhook_limiter = SlidingWindowLimiter(1, 60)
    assert hook(anon, token, {"employee_id": "ZP-1001", "event_id": "a"}).status_code == 503
    assert hook(anon, token, {"employee_id": "ZP-1001", "event_id": "b"}).status_code == 429


def test_same_email_waits_for_hr(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    fake.employees = [synthetic_employee(1)]
    token = _secret(_admin(zclient, t))
    hr = login(zclient(), t.email("HR_RECRUITER"))
    r = hr.post("/api/v1/candidates", headers=csrf_headers(hr),
                json={"full_name": "Manually Added", "email": "synthetic.employee1@example.com",
                      "position": "Manual Position"})  # fmt: skip
    assert r.status_code == 201, r.text
    r = hook(zclient(), token, {"employee_id": "ZP-1001"})
    assert r.status_code == 200 and r.json()["result"] == "SKIPPED"
    assert "Confirm linking" in r.json()["message"]
    [cand] = _candidates(owner_engine, t.org_id)
    assert cand.position == "Manual Position"  # untouched until HR confirms the link
    with Session(owner_engine) as db:
        assert db.execute(select(func.count()).select_from(ExternalCandidateMapping).where(
            ExternalCandidateMapping.organization_id == t.org_id)).scalar_one() == 0  # fmt: skip


def test_alias_path_tenant_isolation_and_write_once_history(
    zclient: Any, make_tenant: Any, fake: FakeZoho, owner_engine: Any, app_engine: Any
) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    fake.employees = [synthetic_employee(1)]
    token_a = _secret(_admin(zclient, a))
    fake.good_codes.add("good-code")  # a fresh (single-use) authorisation code for tenant B
    admin_b = _admin(zclient, b)
    token_b = _secret(admin_b)
    anon = zclient()
    r = hook(anon, token_a, {"employee_id": "ZP-1001"}, path="/api/integrations/zoho/webhook")
    assert r.status_code == 200 and r.json()["result"] == "CREATED"  # the specification's path
    assert hook(anon, token_b, {"employee_id": "ZP-1001"}).json()["result"] == "CREATED"
    # Each secret acts only for its own organisation.
    assert len(_candidates(owner_engine, a.org_id)) == 1
    assert len(_candidates(owner_engine, b.org_id)) == 1
    assert len(admin_b.get(f"{API}/webhook-events").json()) == 1

    sql_fails(owner_engine, "write-once",
              "UPDATE integration_webhook_events SET result = 'FAILED' WHERE organization_id = :o",
              {"o": str(a.org_id)})  # fmt: skip
    sql_fails(owner_engine, "write-once",
              "DELETE FROM integration_webhook_events WHERE organization_id = :o",
              {"o": str(a.org_id)})  # fmt: skip
    for stmt in ("UPDATE integration_webhook_keys SET token_hash = token_hash",
                 "DELETE FROM integration_webhook_keys"):  # fmt: skip
        with Session(app_engine) as db:
            db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(a.org_id)})
            with pytest.raises(DBAPIError):
                db.execute(text(stmt))
            db.rollback()
