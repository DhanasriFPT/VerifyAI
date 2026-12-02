"""Zoho People connection (Milestone 1) through the real API and database, with a fake Zoho.

Synthetic data only. No network: every Zoho call goes to ``tests.zoho_fake.FakeZoho``.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.zoho_fake import ZOHO_SETTINGS, FakeZoho
from verifyai.core.config import Settings
from verifyai.main import create_app
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.integrations.models import IntegrationConnection, IntegrationSyncLog

pytestmark = pytest.mark.integration

API = "/api/v1/integrations/zoho"
ZOHO = ZOHO_SETTINGS


def _actions(owner_engine: Any, org_id: Any) -> list[tuple[str, str, dict[str, Any]]]:
    with Session(owner_engine) as db:
        rows = db.execute(
            select(AuditLog.action, AuditLog.outcome, AuditLog.details)
            .where(AuditLog.organization_id == org_id, AuditLog.action.like("integration.%"))
            .order_by(AuditLog.seq)
        ).all()
    return [(a, o, d or {}) for a, o, d in rows]


def _conn(owner_engine: Any, org_id: Any) -> IntegrationConnection | None:
    with Session(owner_engine) as db:
        return db.execute(
            select(IntegrationConnection).where(IntegrationConnection.organization_id == org_id)
        ).scalar_one_or_none()


def _connect_oauth(c: TestClient, *, code: str = "good-code", server: str | None = None) -> Any:
    r = c.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(c))
    assert r.status_code == 200, r.text
    q = parse_qs(urlsplit(r.json()["authorization_url"]).query)
    body = {
        "state": q["state"][0],
        "code": code,
        "accounts_server": server or "https://accounts.zoho.in",
    }
    return c.post(f"{API}/callback", json=body, headers=csrf_headers(c)), q["state"][0]


def _no_secrets(fake: FakeZoho, *texts: str) -> None:
    for secret in [*fake.issued, "synthetic-client-secret", "good-code"]:
        for t in texts:
            assert secret not in t, "a secret leaked"


def test_not_configured_is_reported_and_refused(
    make_client: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(make_client(), t.email("ADMIN"))
    r = admin.get(API)
    assert r.status_code == 200
    v = r.json()
    assert v["status"] == "NOT_CONFIGURED" and v["configured"] is False
    assert v["missing_settings"] == ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REDIRECT_URI"]
    r = admin.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(admin))
    assert r.status_code == 422 and r.json()["reason"] == "not_configured"
    assert [(a, o) for a, o, _ in _actions(owner_engine, t.org_id)] == [
        ("integration.connect_started", "FAILURE")
    ]


def test_role_based_access(zclient: Any, make_tenant: Any) -> None:
    t = make_tenant()
    for role, read, manage in (
        ("ADMIN", 200, 200),
        ("AUDITOR", 200, 403),
        ("HR_RECRUITER", 403, 403),
        ("BGV_ANALYST", 403, 403),
    ):
        c = login(zclient(), t.email(role))
        assert c.get(API).status_code == read, role
        assert c.get(f"{API}/history").status_code == read, role
        r = c.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(c))
        assert r.status_code == manage, role
        for path in ("test", "disconnect"):
            r = c.post(f"{API}/{path}", headers=csrf_headers(c))
            assert r.status_code in ((409,) if manage == 200 else (403,)), (role, path)


def test_csrf_is_required(zclient: Any, make_tenant: Any) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    assert admin.post(f"{API}/connect", json={"method": "oauth"}).status_code == 403


def test_oauth_connect_stores_only_an_encrypted_refresh_token(
    zclient: Any, make_tenant: Any, owner_engine: Any, fake: FakeZoho, caplog: Any
) -> None:
    caplog.set_level(logging.DEBUG)
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    r0 = admin.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(admin))
    url = urlsplit(r0.json()["authorization_url"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert (url.netloc, url.path) == ("accounts.zoho.in", "/oauth/v2/auth")
    assert q["access_type"] == "offline" and q["prompt"] == "consent"
    assert q["redirect_uri"] == ZOHO["zoho_redirect_uri"] and len(q["state"]) >= 32
    assert "synthetic-client-secret" not in r0.text
    # Only the hash of the state is stored.
    pending = _conn(owner_engine, t.org_id)
    assert pending and pending.oauth_state_hash and q["state"] not in pending.oauth_state_hash

    r = admin.post(
        f"{API}/callback",
        json={
            "state": q["state"],
            "code": "good-code",
            "accounts_server": "https://accounts.zoho.in",
        },
        headers=csrf_headers(admin),
    )
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["status"] == "CONNECTED" and v["credential_source"] == "OAUTH"
    assert v["accounts_server"] == "https://accounts.zoho.in"
    assert v["connected_by_name"] == "Synthetic Admin"

    conn = _conn(owner_engine, t.org_id)
    assert conn and conn.refresh_token_ciphertext and conn.oauth_state_hash is None
    refresh = next(s for s in fake.issued if ".rt." in s)
    assert refresh.encode() not in conn.refresh_token_ciphertext
    with owner_engine.connect() as db:
        dump = json.dumps(
            [
                list(map(str, row))
                for row in db.execute(text("SELECT * FROM integration_connections"))
            ]
        )
    _no_secrets(fake, dump)

    actions = _actions(owner_engine, t.org_id)
    assert [(a, o) for a, o, _ in actions] == [
        ("integration.connect_started", "SUCCESS"),
        ("integration.connected", "SUCCESS"),
    ]
    _no_secrets(
        fake, json.dumps([d for _, _, d in actions]), r.text, admin.get(API).text, caplog.text
    )


def test_oauth_state_is_single_use_user_bound_and_expires(
    zclient: Any, make_tenant: Any, owner_engine: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN",))
    t2 = make_tenant(("ADMIN",), org=t)
    a1 = login(zclient(), t.email("ADMIN"))
    a2 = login(zclient(), t2.email("ADMIN"))

    # Replay of a used state.
    r, state = _connect_oauth(a1)
    assert r.status_code == 200
    fake.good_codes.add("code-2")
    r = a1.post(
        f"{API}/callback", json={"state": state, "code": "code-2"}, headers=csrf_headers(a1)
    )
    assert r.status_code == 422 and r.json()["reason"] == "invalid_state"

    # A state started by another administrator.
    r = a1.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(a1))
    state = parse_qs(urlsplit(r.json()["authorization_url"]).query)["state"][0]
    r = a2.post(
        f"{API}/callback", json={"state": state, "code": "code-2"}, headers=csrf_headers(a2)
    )
    assert r.status_code == 422 and r.json()["reason"] == "invalid_state"

    # An expired state.
    r = a1.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(a1))
    state = parse_qs(urlsplit(r.json()["authorization_url"]).query)["state"][0]
    with Session(owner_engine) as db:
        db.execute(
            update(IntegrationConnection)
            .where(IntegrationConnection.organization_id == t.org_id)
            .values(oauth_state_expires_at=text("now() - interval '1 minute'"))
        )
        db.commit()
    r = a1.post(
        f"{API}/callback", json={"state": state, "code": "code-2"}, headers=csrf_headers(a1)
    )
    assert r.status_code == 422 and r.json()["reason"] == "invalid_state"
    assert "code-2" in fake.good_codes  # no code exchange was attempted


def test_untrusted_accounts_server_and_bad_codes_are_refused(
    zclient: Any, make_tenant: Any, owner_engine: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    r, _ = _connect_oauth(admin, server="https://evil.example.com")
    assert r.status_code == 422 and r.json()["reason"] == "invalid_accounts_server"
    assert not fake.calls("/oauth/v2/token")  # the client secret never left
    assert all(req.url.host != "evil.example.com" for req in fake.requests)

    r, _ = _connect_oauth(admin, code="wrong-code")
    assert r.status_code == 422 and r.json()["reason"] == "invalid_code"

    r = admin.post(f"{API}/connect", json={"method": "oauth"}, headers=csrf_headers(admin))
    state = parse_qs(urlsplit(r.json()["authorization_url"]).query)["state"][0]
    r = admin.post(
        f"{API}/callback",
        json={"state": state, "error": "access_denied"},
        headers=csrf_headers(admin),
    )
    assert r.status_code == 422 and r.json()["reason"] == "access_denied"
    assert admin.get(API).json()["status"] == "NOT_CONNECTED"
    outcomes = [(a, o, d.get("error")) for a, o, d in _actions(owner_engine, t.org_id)]
    assert ("integration.connected", "FAILURE", "invalid_accounts_server") in outcomes
    assert ("integration.connected", "FAILURE", "invalid_code") in outcomes
    assert ("integration.connected", "FAILURE", "access_denied") in outcomes


def test_test_connection_refreshes_an_expired_token_and_records_history(
    zclient: Any, make_tenant: Any, owner_engine: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN", "AUDITOR"))
    admin = login(zclient(), t.email("ADMIN"))
    assert _connect_oauth(admin)[0].status_code == 200

    r = admin.post(f"{API}/test", headers=csrf_headers(admin))
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    refreshes = len(fake.calls("/oauth/v2/token"))

    fake.expire_access_tokens()  # Zoho now rejects the cached access token
    r = admin.post(f"{API}/test", headers=csrf_headers(admin))
    assert r.json()["ok"] is True
    assert len(fake.calls("/oauth/v2/token")) == refreshes + 1  # refreshed once, then retried
    v = r.json()["connection"]
    assert v["status"] == "CONNECTED" and v["last_test_ok"] is True and v["last_tested_at"]

    history = login(zclient(), t.email("AUDITOR")).get(f"{API}/history").json()
    assert [(h["kind"], h["status"], h["summary"]) for h in history] == [
        ("CONNECTION_TEST", "SUCCEEDED", {"records_read": 1}),
        ("CONNECTION_TEST", "SUCCEEDED", {"records_read": 1}),
    ]
    assert history[0]["triggered_by_name"] == "Synthetic Admin"
    _no_secrets(fake, json.dumps(history))


def test_revoked_authorisation_marks_the_connection_for_reconnect(
    zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    assert _connect_oauth(admin)[0].status_code == 200
    fake.revoke_all()  # e.g. the user removed VerifyAI's access in their Zoho account

    r = admin.post(f"{API}/test", headers=csrf_headers(admin))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and "Connect again" in body["message"]
    assert body["connection"]["status"] == "ERROR"
    history = admin.get(f"{API}/history").json()
    assert history[0]["status"] == "FAILED" and "Connect again" in history[0]["error"]

    # Reconnecting clears the error.
    fake.good_codes.add("code-again")
    assert _connect_oauth(admin, code="code-again")[0].json()["status"] == "CONNECTED"


def test_disconnect_revokes_and_deletes_the_token(
    zclient: Any, make_tenant: Any, owner_engine: Any, fake: FakeZoho
) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    assert _connect_oauth(admin)[0].status_code == 200
    refresh = next(s for s in fake.issued if ".rt." in s)

    r = admin.post(f"{API}/disconnect", headers=csrf_headers(admin))
    assert r.status_code == 200 and r.json()["status"] == "NOT_CONNECTED"
    assert fake.revoked == [refresh]
    assert not fake.calls("/oauth/v2/token/revoke")[0].url.query  # token in the body only
    conn = _conn(owner_engine, t.org_id)
    assert conn and conn.refresh_token_ciphertext is None and conn.credential_source is None
    assert conn.status == "DISCONNECTED" and conn.disconnected_at

    r = admin.post(f"{API}/disconnect", headers=csrf_headers(admin))
    assert r.status_code == 409 and r.json()["reason"] == "not_connected"
    assert admin.post(f"{API}/test", headers=csrf_headers(admin)).status_code == 409
    details = [d for a, _, d in _actions(owner_engine, t.org_id) if a == "integration.disconnected"]
    assert details[0]["revoked_at_zoho"] is True


def test_environment_refresh_token_is_never_stored(
    settings: Settings, make_tenant: Any, owner_engine: Any, fake: FakeZoho
) -> None:
    token = fake.new_refresh_token()
    app = create_app(settings.model_copy(update={**ZOHO, "zoho_refresh_token": SecretStr(token)}))
    app.state.zoho_transport = fake.transport
    t = make_tenant(("ADMIN",))
    with TestClient(app) as c:
        admin = login(c, t.email("ADMIN"))
        assert admin.get(API).json()["environment_token_available"] is True
        r = admin.post(
            f"{API}/connect", json={"method": "environment_token"}, headers=csrf_headers(admin)
        )
        assert r.status_code == 200, r.text
        assert r.json()["authorization_url"] is None
        assert r.json()["connection"]["credential_source"] == "ENVIRONMENT"
        assert admin.post(f"{API}/test", headers=csrf_headers(admin)).json()["ok"] is True
        r = admin.post(f"{API}/disconnect", headers=csrf_headers(admin))
        assert r.status_code == 200
    conn = _conn(owner_engine, t.org_id)
    assert conn and conn.refresh_token_ciphertext is None
    assert fake.revoked == []  # the server's own token is not revoked by a tenant disconnect


def test_missing_environment_token_is_refused(zclient: Any, make_tenant: Any) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    r = admin.post(
        f"{API}/connect", json={"method": "environment_token"}, headers=csrf_headers(admin)
    )
    assert r.status_code == 422 and r.json()["reason"] == "env_token_missing"


def test_connections_are_isolated_per_organisation(
    zclient: Any, make_tenant: Any, app_engine: Any, owner_engine: Any
) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    admin_a = login(zclient(), a.email("ADMIN"))
    assert _connect_oauth(admin_a)[0].status_code == 200
    assert admin_a.post(f"{API}/test", headers=csrf_headers(admin_a)).json()["ok"] is True

    admin_b = login(zclient(), b.email("ADMIN"))
    assert admin_b.get(API).json()["status"] == "NOT_CONNECTED"
    assert admin_b.get(f"{API}/history").json() == []
    assert admin_b.post(f"{API}/test", headers=csrf_headers(admin_b)).status_code == 409

    # Row-level security: tenant B's database context cannot see tenant A's rows.
    with Session(app_engine) as db:
        db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(b.org_id)})
        assert db.execute(select(IntegrationConnection)).scalars().all() == []
        assert db.execute(select(IntegrationSyncLog)).scalars().all() == []


def test_app_role_cannot_delete_connections_or_rewrite_history(
    zclient: Any, make_tenant: Any, app_engine: Any
) -> None:
    t = make_tenant(("ADMIN",))
    admin = login(zclient(), t.email("ADMIN"))
    assert _connect_oauth(admin)[0].status_code == 200
    admin.post(f"{API}/test", headers=csrf_headers(admin))
    for stmt in (
        "DELETE FROM integration_connections",
        "DELETE FROM integration_sync_logs",
        "UPDATE integration_sync_logs SET kind = 'WEBHOOK'",
    ):
        with Session(app_engine) as db:
            db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(t.org_id)})
            with pytest.raises(DBAPIError):
                db.execute(text(stmt))
            db.rollback()
