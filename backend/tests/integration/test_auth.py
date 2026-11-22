from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from tests.conftest import TEST_PASSWORD, csrf_headers, login
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.identity.models import AuthSession, User

pytestmark = pytest.mark.integration


def _audit_actions(owner_engine: Engine, org_id: object) -> list[str]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(AuditLog.action)
                .where(AuditLog.organization_id == org_id)
                .order_by(AuditLog.seq)
            ).scalars()
        )


def test_login_sets_hardened_cookies_and_returns_profile(client: TestClient, make_tenant) -> None:
    t = make_tenant(("ADMIN",))
    resp = client.post(
        "/api/v1/auth/login", json={"email": t.email("ADMIN").upper(), "password": TEST_PASSWORD}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["user"]["email"] == t.email("ADMIN")
    assert body["roles"] == ["ADMIN"]
    assert "users:manage" in body["permissions"]
    assert "password" not in resp.text.lower()

    cookies = resp.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("verifyai_session="))
    csrf_cookie = next(c for c in cookies if c.startswith("verifyai_csrf="))
    assert "HttpOnly" in session_cookie and "SameSite=strict" in session_cookie
    assert "Path=/api" in session_cookie
    assert "HttpOnly" not in csrf_cookie and "SameSite=strict" in csrf_cookie


def test_session_token_is_stored_only_as_digest(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    raw = client.cookies.get("verifyai_session")
    with Session(owner_engine) as db:
        stored = db.execute(
            select(AuthSession.token_hash).where(AuthSession.user_id == t.user_id("ADMIN"))
        ).scalar_one()
    assert raw and raw.encode() not in stored and len(stored) == 32


def test_wrong_password_and_unknown_email_get_identical_generic_errors(
    client: TestClient, make_tenant
) -> None:
    t = make_tenant(("ADMIN",))
    bad_pw = client.post("/api/v1/auth/login", json={"email": t.email("ADMIN"), "password": "nope"})
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "nobody@unknown.example.com", "password": "nope"}
    )
    assert bad_pw.status_code == unknown.status_code == 401
    assert bad_pw.headers["content-type"].startswith("application/problem+json")

    def strip(r: Response) -> dict[str, object]:
        return {k: v for k, v in r.json().items() if k != "request_id"}

    assert strip(bad_pw) == strip(unknown)
    assert bad_pw.json()["title"] == "Invalid email or password"


def test_account_locks_after_repeated_failures(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("ADMIN",))
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"email": t.email("ADMIN"), "password": "bad"})
        assert r.status_code == 401
    # Locked now - even the correct password is refused.
    r = client.post(
        "/api/v1/auth/login", json={"email": t.email("ADMIN"), "password": TEST_PASSWORD}
    )
    assert r.status_code == 429
    actions = _audit_actions(owner_engine, t.org_id)
    assert actions.count("auth.login_failed") == 6
    assert "auth.account_locked" in actions


def test_failure_audit_is_persisted_and_contains_no_secrets(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("ADMIN",))
    client.post("/api/v1/auth/login", json={"email": t.email("ADMIN"), "password": "WrongPw-999"})
    with Session(owner_engine) as db:
        row = db.execute(
            select(AuditLog).where(
                AuditLog.organization_id == t.org_id, AuditLog.action == "auth.login_failed"
            )
        ).scalar_one()
    assert row.details == {"reason": "bad_password"}
    assert "WrongPw-999" not in str(row.details)


def test_me_requires_authentication(client: TestClient) -> None:
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    assert r.json()["type"] == "urn:verifyai:problem:not_authenticated"


def test_logout_requires_csrf_then_revokes_session(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    assert client.get("/api/v1/auth/me").status_code == 200

    no_csrf = client.post("/api/v1/auth/logout")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["type"] == "urn:verifyai:problem:csrf_failed"
    wrong_csrf = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "forged"})
    assert wrong_csrf.status_code == 403

    stolen = client.cookies.get("verifyai_session")
    ok = client.post("/api/v1/auth/logout", headers=csrf_headers(client))
    assert ok.status_code == 204
    # Replaying the old session token after logout fails (server-side revocation).
    client.cookies.set("verifyai_session", stolen or "", path="/api")
    assert client.get("/api/v1/auth/me").status_code == 401


def test_idle_session_expires(client: TestClient, make_tenant, owner_engine) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    with Session(owner_engine) as db:
        db.execute(
            text("UPDATE auth_sessions SET last_seen_at = :ts WHERE user_id = :u"),
            {"ts": datetime.now(UTC) - timedelta(hours=2), "u": t.user_id("ADMIN")},
        )
        db.commit()
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    with Session(owner_engine) as db:
        reason = db.execute(
            select(AuthSession.revoked_reason).where(AuthSession.user_id == t.user_id("ADMIN"))
        ).scalar_one()
    assert reason == "idle_timeout"


def test_disabled_user_cannot_login_and_existing_session_stops_working(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    with Session(owner_engine) as db:
        user = db.get(User, t.user_id("ADMIN"))
        assert user is not None
        user.status = "DISABLED"
        db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401
    r = client.post(
        "/api/v1/auth/login", json={"email": t.email("ADMIN"), "password": TEST_PASSWORD}
    )
    assert r.status_code == 401


def test_candidate_only_account_cannot_use_staff_login(client: TestClient, make_tenant) -> None:
    t = make_tenant(("CANDIDATE",))
    r = client.post(
        "/api/v1/auth/login", json={"email": t.email("CANDIDATE"), "password": TEST_PASSWORD}
    )
    assert r.status_code == 401


def test_ip_rate_limit(client: TestClient, settings) -> None:
    statuses = [
        client.post(
            "/api/v1/auth/login", json={"email": f"x{i}@unknown.example.com", "password": "x"}
        ).status_code
        for i in range(settings.login_ip_max_attempts + 1)
    ]
    assert statuses[-1] == 429
    assert set(statuses[:-1]) == {401}


def test_successful_login_is_audited(client: TestClient, make_tenant, owner_engine) -> None:
    t = make_tenant(("AUDITOR",))
    login(client, t.email("AUDITOR"))
    assert _audit_actions(owner_engine, t.org_id) == ["auth.login_succeeded"]
