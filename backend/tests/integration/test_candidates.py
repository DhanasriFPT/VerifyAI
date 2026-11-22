"""Candidate management: create, list/search, details, validation, roles, isolation, audit."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.cases.models import Candidate

pytestmark = pytest.mark.integration


def candidate_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "full_name": "Synthetic Ananya",
        "email": f"ananya.{uuid.uuid4().hex[:8]}@synthetic-candidate.example.com",
        "phone": "+91 98765 43210",
        "position": "QA Engineer",
        "department": "Quality Engineering",
        "location": "Bengaluru",
        "expected_joining_date": "2027-01-15",
    }
    body.update(overrides)
    return body


def create(client: TestClient, **overrides: Any) -> dict[str, Any]:
    r = client.post(
        "/api/v1/candidates", json=candidate_body(**overrides), headers=csrf_headers(client)
    )
    assert r.status_code == 201, r.text
    data: dict[str, Any] = r.json()
    return data


def test_hr_creates_candidate_with_sequential_code(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    first, second = create(client), create(client)
    assert first["candidate_code"] == "CAND-00001" and second["candidate_code"] == "CAND-00002"
    assert first["phone"] == "+91 98765 43210"
    assert first["expected_joining_date"] == "2027-01-15"


def test_candidate_creation_is_audited_without_personal_data(
    client: TestClient, make_tenant, owner_engine: Engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    c = create(client)
    with Session(owner_engine) as db:
        row = db.execute(
            select(AuditLog).where(
                AuditLog.organization_id == t.org_id, AuditLog.action == "candidate.created"
            )
        ).scalar_one()
    assert row.entity_id == c["id"] and row.details["candidate_code"] == "CAND-00001"
    flat = str(row.details)
    for pii in (c["email"], c["full_name"], "98765", "Bengaluru"):
        assert pii not in flat


def test_duplicate_email_in_same_org_conflicts(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    c = create(client)
    r = client.post(
        "/api/v1/candidates",
        json=candidate_body(email=c["email"].upper()),
        headers=csrf_headers(client),
    )
    assert r.status_code == 409


def test_same_email_allowed_in_another_tenant(client: TestClient, make_client, make_tenant) -> None:
    a, b = make_tenant(("HR_RECRUITER",)), make_tenant(("HR_RECRUITER",))
    login(client, a.email("HR_RECRUITER"))
    email = create(client)["email"]
    other = login(make_client(), b.email("HR_RECRUITER"))
    r = other.post(
        "/api/v1/candidates", json=candidate_body(email=email), headers=csrf_headers(other)
    )
    assert r.status_code == 201


@pytest.mark.parametrize(
    "bad",
    [{"email": "not-an-email"}, {"full_name": "  "}, {"position": ""}, {"phone": "12"}],
)
def test_validation(client: TestClient, make_tenant, bad: dict[str, Any]) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    r = client.post("/api/v1/candidates", json=candidate_body(**bad), headers=csrf_headers(client))
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("role", "create_status"),
    [("ADMIN", 201), ("HR_RECRUITER", 201), ("BGV_ANALYST", 403), ("AUDITOR", 403)],
)
def test_who_can_create_and_read(
    client: TestClient, make_tenant, role: str, create_status: int
) -> None:
    t = make_tenant((role,))
    login(client, t.email(role))
    r = client.post("/api/v1/candidates", json=candidate_body(), headers=csrf_headers(client))
    assert r.status_code == create_status
    read = client.get("/api/v1/candidates").status_code
    assert read == (403 if role == "AUDITOR" else 200)


def test_list_search_and_pagination(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    create(client, full_name="Synthetic Priya Nair")
    create(client, full_name="Synthetic Rohan Das")
    target = create(client, full_name="Synthetic 100%_Match")
    names = [c["full_name"] for c in client.get("/api/v1/candidates?q=priya").json()["items"]]
    assert names == ["Synthetic Priya Nair"]
    by_code = client.get(f"/api/v1/candidates?q={target['candidate_code']}").json()["items"]
    assert [c["id"] for c in by_code] == [target["id"]]
    # LIKE wildcards are matched literally, not as patterns.
    literal = client.get("/api/v1/candidates", params={"q": "100%_"}).json()["items"]
    assert [c["id"] for c in literal] == [target["id"]]
    page1 = client.get("/api/v1/candidates?limit=2").json()
    page2 = client.get(f"/api/v1/candidates?limit=2&cursor={page1['next_cursor']}").json()
    ids = [c["id"] for c in page1["items"] + page2["items"]]
    assert len(ids) == len(set(ids)) == 3


def test_details_include_cases_and_are_access_audited(
    client: TestClient, make_tenant, owner_engine: Engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    c = create(client)
    detail = client.get(f"/api/v1/candidates/{c['id']}").json()
    assert detail["cases"] == [] and detail["can_manage"] is True
    with Session(owner_engine) as db:
        viewed = db.execute(
            select(AuditLog.id).where(
                AuditLog.action == "candidate.viewed", AuditLog.entity_id == c["id"]
            )
        ).all()
    assert len(viewed) == 1


def test_cross_tenant_candidate_is_not_found(client: TestClient, make_client, make_tenant) -> None:
    a, b = make_tenant(("HR_RECRUITER",)), make_tenant(("HR_RECRUITER",))
    login(client, a.email("HR_RECRUITER"))
    mine = create(client)
    other = login(make_client(), b.email("HR_RECRUITER"))
    assert other.get(f"/api/v1/candidates/{mine['id']}").status_code == 404
    assert mine["id"] not in {c["id"] for c in other.get("/api/v1/candidates").json()["items"]}


def test_codes_are_per_tenant(client: TestClient, make_client, make_tenant, owner_engine) -> None:
    a, b = make_tenant(("HR_RECRUITER",)), make_tenant(("HR_RECRUITER",))
    login(client, a.email("HR_RECRUITER"))
    create(client)
    other = login(make_client(), b.email("HR_RECRUITER"))
    assert create(other)["candidate_code"] == "CAND-00001"
    with Session(owner_engine) as db:
        codes = db.execute(
            select(Candidate.candidate_code).where(
                Candidate.organization_id.in_([a.org_id, b.org_id])
            )
        ).scalars()
        assert sorted(codes) == ["CAND-00001", "CAND-00001"]
