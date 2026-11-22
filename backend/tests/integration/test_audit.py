"""Audit log: append-only enforcement, hash chain integrity and tamper detection."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import login

pytestmark = pytest.mark.integration


def _ctx(conn: Connection, org: uuid.UUID) -> None:
    conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org)})


def test_app_role_cannot_write_audit_table_directly(app_engine: Engine, make_tenant) -> None:
    t = make_tenant(("ADMIN",))
    for sql in (
        "UPDATE audit_logs SET action = 'x'",
        "DELETE FROM audit_logs",
        "TRUNCATE audit_logs",
        "INSERT INTO audit_logs (id, seq, occurred_at, actor_type, action, outcome, details,"
        " prev_hash, row_hash) VALUES (gen_random_uuid(), 1, now(), 'SYSTEM', 'x', 'SUCCESS',"
        " '{}', '', '')",
    ):
        with pytest.raises(DBAPIError, match="permission denied"), app_engine.begin() as conn:
            _ctx(conn, t.org_id)
            conn.execute(text(sql))


def test_even_the_owner_cannot_update_delete_or_truncate(
    owner_engine: Engine, client, make_tenant
) -> None:
    t = make_tenant(("ADMIN",))
    login(client, t.email("ADMIN"))
    for sql in (
        "UPDATE audit_logs SET action = 'tampered' WHERE organization_id = :o",
        "DELETE FROM audit_logs WHERE organization_id = :o",
        "TRUNCATE audit_logs",
    ):
        with pytest.raises(DBAPIError, match="append-only"), owner_engine.begin() as conn:
            conn.execute(text(sql), {"o": t.org_id})


def test_append_rejects_other_tenant(app_engine: Engine, make_tenant) -> None:
    a, b = make_tenant(("ADMIN",)), make_tenant(("ADMIN",))
    with (
        pytest.raises(DBAPIError, match="does not match tenant context"),
        app_engine.begin() as conn,
    ):
        _ctx(conn, a.org_id)
        conn.execute(
            text(
                "SELECT append_audit_log(:o, 'SYSTEM', NULL, 'x', NULL, NULL, NULL, 'SUCCESS',"
                " NULL, NULL, '{}'::jsonb)"
            ),
            {"o": b.org_id},
        )


def test_chain_is_sequential_and_verifies(client: TestClient, make_client, make_tenant) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    for _ in range(3):
        login(make_client(), t.email("HR_RECRUITER"))
    login(client, t.email("ADMIN"))
    items = client.get("/api/v1/audit-logs?limit=200").json()["items"]
    seqs = sorted(i["seq"] for i in items)
    assert seqs == list(range(1, len(seqs) + 1))
    verify = client.get("/api/v1/audit-logs/verify").json()
    assert verify == {"valid": True, "checked": len(seqs), "first_broken_seq": None}


def test_tampering_is_detected(
    client: TestClient, make_client, make_tenant, owner_engine: Engine
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    for _ in range(2):
        login(make_client(), t.email("HR_RECRUITER"))
    # Simulate a privileged attacker who disables the guard trigger and rewrites history.
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_update_delete"))
        conn.execute(
            text(
                'UPDATE audit_logs SET details = \'{"reason":"edited"}\'::jsonb '
                "WHERE organization_id = :o AND seq = 1"
            ),
            {"o": t.org_id},
        )
        conn.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER audit_logs_no_update_delete"))
    login(client, t.email("ADMIN"))
    verify = client.get("/api/v1/audit-logs/verify").json()
    assert verify["valid"] is False and verify["first_broken_seq"] == 1


def test_audit_list_pagination_and_filter(client: TestClient, make_client, make_tenant) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    for _ in range(3):
        login(make_client(), t.email("HR_RECRUITER"))
    login(client, t.email("ADMIN"))
    page1 = client.get("/api/v1/audit-logs?limit=2").json()
    page2 = client.get(f"/api/v1/audit-logs?limit=2&cursor={page1['next_cursor']}").json()
    assert [i["seq"] for i in page1["items"]] == [4, 3]
    assert [i["seq"] for i in page2["items"]] == [2, 1]
    only = client.get("/api/v1/audit-logs?action=auth.login_succeeded").json()["items"]
    assert {i["action"] for i in only} == {"auth.login_succeeded"}
