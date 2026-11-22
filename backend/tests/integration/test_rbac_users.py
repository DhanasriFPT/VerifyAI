from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from verifyai.modules.audit.models import AuditLog

pytestmark = pytest.mark.integration


def _new_user_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "email": f"new.{uuid.uuid4().hex[:8]}@synthetic.example.com",
        "full_name": "Synthetic New Analyst",
        "password": "Another-Synthetic-Pass-1",
        "roles": ["BGV_ANALYST"],
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize(
    ("role", "users_status", "audit_status"),
    [
        ("ADMIN", 200, 200),
        ("AUDITOR", 403, 200),
        ("HR_RECRUITER", 403, 403),
        ("BGV_ANALYST", 403, 403),
    ],
)
def test_role_permissions_are_enforced_server_side(
    client: TestClient, make_tenant, role: str, users_status: int, audit_status: int
) -> None:
    t = make_tenant((role,))
    login(client, t.email(role))
    assert client.get("/api/v1/users").status_code == users_status
    assert client.get("/api/v1/audit-logs").status_code == audit_status


def test_permission_denial_is_audited(client: TestClient, make_tenant, owner_engine) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    assert client.get("/api/v1/users").status_code == 403
    with Session(owner_engine) as db:
        row = db.execute(
            select(AuditLog).where(
                AuditLog.organization_id == t.org_id, AuditLog.action == "authz.permission_denied"
            )
        ).scalar_one()
    assert row.outcome == "DENIED"
    assert row.details["permission"] == "users:read"


def test_admin_creates_user_who_can_then_login(
    client: TestClient, make_client, make_tenant
) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    body = _new_user_body()
    r = client.post("/api/v1/users", json=body, headers=csrf_headers(client))
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["roles"] == ["BGV_ANALYST"] and "password" not in r.text

    other = make_client()
    login(other, str(body["email"]), str(body["password"]))
    assert other.get("/api/v1/auth/me").json()["organization"]["id"] == str(t.org_id)


def test_create_user_requires_csrf(client: TestClient, make_tenant) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    assert client.post("/api/v1/users", json=_new_user_body()).status_code == 403


def test_create_user_rejects_candidate_role_and_weak_password(
    client: TestClient, make_tenant
) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    h = csrf_headers(client)
    assert (
        client.post(
            "/api/v1/users", json=_new_user_body(roles=["CANDIDATE"]), headers=h
        ).status_code
        == 422
    )
    assert (
        client.post("/api/v1/users", json=_new_user_body(password="short"), headers=h).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/users", json=_new_user_body(roles=["SUPERUSER"]), headers=h
        ).status_code
        == 422
    )


def test_validation_errors_never_echo_submitted_values(client: TestClient, make_tenant) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    r = client.post(
        "/api/v1/users", json=_new_user_body(password="leak-me"), headers=csrf_headers(client)
    )
    assert r.status_code == 422 and "leak-me" not in r.text


def test_duplicate_email_conflicts_even_across_tenants(client: TestClient, make_tenant) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    login(client, a.email("ADMIN"))
    r = client.post(
        "/api/v1/users", json=_new_user_body(email=b.email("ADMIN")), headers=csrf_headers(client)
    )
    assert r.status_code == 409


def test_hr_cannot_create_users(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    r = client.post("/api/v1/users", json=_new_user_body(), headers=csrf_headers(client))
    assert r.status_code == 403


def test_user_list_pagination(client: TestClient, make_tenant) -> None:
    t = make_tenant()
    login(client, t.email("ADMIN"))
    first = client.get("/api/v1/users?limit=3").json()
    assert len(first["items"]) == 3 and first["next_cursor"]
    second = client.get(f"/api/v1/users?limit=3&cursor={first['next_cursor']}").json()
    ids = [u["id"] for u in first["items"] + second["items"]]
    assert len(ids) == len(set(ids)) == 4
    assert client.get("/api/v1/users?cursor=%%%").status_code == 400
