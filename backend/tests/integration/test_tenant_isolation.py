"""Tenant isolation at the API layer and directly at the database (RLS) layer."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import login

pytestmark = pytest.mark.integration


def test_user_list_only_shows_own_tenant(client: TestClient, make_tenant) -> None:
    a, b = make_tenant(), make_tenant()
    login(client, a.email("ADMIN"))
    emails = {u["email"] for u in client.get("/api/v1/users?limit=100").json()["items"]}
    assert emails == {a.email(r) for r in a.users}
    assert not emails & {b.email(r) for r in b.users}


def test_cross_tenant_user_lookup_returns_404(client: TestClient, make_tenant) -> None:
    a, b = make_tenant(), make_tenant()
    login(client, a.email("ADMIN"))
    r = client.get(f"/api/v1/users/{b.user_id('ADMIN')}")
    assert r.status_code == 404  # indistinguishable from a non-existent id
    assert client.get(f"/api/v1/users/{uuid.uuid4()}").status_code == 404


def test_audit_log_only_shows_own_tenant(client: TestClient, make_client, make_tenant) -> None:
    a, b = make_tenant(), make_tenant()
    login(make_client(), b.email("ADMIN"))  # creates audit rows in tenant B
    login(client, a.email("AUDITOR"))
    items = client.get("/api/v1/audit-logs?limit=200").json()["items"]
    entity_ids = {i["entity_id"] for i in items}
    assert str(b.user_id("ADMIN")) not in entity_ids
    assert all(i["actor_id"] in (None, str(a.user_id("AUDITOR"))) for i in items)


def _as_app(app_engine: Engine, org: uuid.UUID | None, sql: str, **params: object) -> list[object]:
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org or "")})
        return list(conn.execute(text(sql), params).scalars())


def test_rls_scopes_rows_to_tenant_context(app_engine: Engine, make_tenant) -> None:
    a, b = make_tenant(), make_tenant()
    rows = _as_app(app_engine, a.org_id, "SELECT organization_id FROM users")
    assert rows and set(rows) == {a.org_id}
    assert _as_app(app_engine, a.org_id, "SELECT id FROM organizations") == [a.org_id]
    assert b.org_id not in _as_app(app_engine, a.org_id, "SELECT organization_id FROM user_roles")


def test_rls_fails_closed_without_context(app_engine: Engine, make_tenant) -> None:
    make_tenant()
    tables = (
        "organizations",
        "users",
        "user_roles",
        "auth_sessions",
        "audit_logs",
        "candidates",
        "bgv_cases",
    )
    for table in tables:
        assert _as_app(app_engine, None, f"SELECT count(*) FROM {table}") == [0]


def test_rls_blocks_writes_into_another_tenant(app_engine: Engine, make_tenant) -> None:
    a, b = make_tenant(), make_tenant()
    with pytest.raises(DBAPIError, match="row-level security"):
        _as_app(
            app_engine,
            a.org_id,
            "INSERT INTO users (organization_id, email, full_name)"
            " VALUES (:o, :e, 'x') RETURNING id",
            o=b.org_id,
            e=f"intruder-{uuid.uuid4().hex[:8]}@x.example.com",
        )
    # Updates to another tenant's rows silently match nothing.
    updated = _as_app(
        app_engine,
        a.org_id,
        "UPDATE users SET full_name = 'pwned' WHERE organization_id = :o RETURNING id",
        o=b.org_id,
    )
    assert updated == []


def test_app_role_cannot_delete_or_alter_schema(app_engine: Engine, make_tenant) -> None:
    a = make_tenant()
    with pytest.raises(DBAPIError, match="permission denied"):
        _as_app(app_engine, a.org_id, "DELETE FROM users RETURNING id")
    with pytest.raises(DBAPIError, match=r"must be owner|permission denied"):
        _as_app(app_engine, a.org_id, "ALTER TABLE users DISABLE ROW LEVEL SECURITY")


def test_rls_isolates_candidates_and_cases(app_engine: Engine, make_tenant, make_case) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    a_case, b_case = make_case(a, "DRAFT"), make_case(b, "DRAFT")
    assert _as_app(app_engine, a.org_id, "SELECT id FROM bgv_cases") == [a_case]
    assert b_case not in _as_app(app_engine, a.org_id, "SELECT id FROM bgv_cases")
    assert set(_as_app(app_engine, a.org_id, "SELECT organization_id FROM candidates")) == {
        a.org_id
    }
    hijack = _as_app(
        app_engine,
        a.org_id,
        "UPDATE bgv_cases SET status = 'CANCELLED' WHERE id = :c RETURNING id",
        c=b_case,
    )
    assert hijack == []
    with pytest.raises(DBAPIError, match="permission denied"):
        _as_app(app_engine, a.org_id, "DELETE FROM bgv_cases RETURNING id")
