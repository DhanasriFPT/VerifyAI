"""BGV case management: HR flow, ownership rules, state rules, invitations, isolation, audit."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_candidates import create as create_candidate
from verifyai.core.notifications import MemoryNotifier
from verifyai.core.security import token_digest
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.cases.models import CaseInvitation

pytestmark = pytest.mark.integration

DUE = (date.today() + timedelta(days=14)).isoformat()


def new_case(client: TestClient, candidate_id: str, **overrides: Any) -> TestClient | Any:
    body: dict[str, Any] = {
        "candidate_id": candidate_id,
        "due_date": DUE,
        "required_evidence": ["IDENTITY_DOCUMENT", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE"],
    }
    body.update(overrides)
    return client.post("/api/v1/cases", json=body, headers=csrf_headers(client))


def hr_with_case(client: TestClient, tenant: Any, **overrides: Any) -> dict[str, Any]:
    login(client, tenant.email("HR_RECRUITER"))
    cand = create_candidate(client)
    r = new_case(client, cand["id"], **overrides)
    assert r.status_code == 201, r.text
    data: dict[str, Any] = r.json()
    return data


def post(client: TestClient, path: str, json: Any = None) -> Any:
    return client.post(path, json=json, headers=csrf_headers(client))


def actions(owner_engine: Engine, case_id: str) -> list[str]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(AuditLog.action).where(AuditLog.case_id == case_id).order_by(AuditLog.seq)
            ).scalars()
        )


def notifier(app: FastAPI) -> MemoryNotifier:
    n = app.state.notifier
    assert isinstance(n, MemoryNotifier)
    return n


# --- create ---------------------------------------------------------------------------------


def test_hr_creates_draft_case_with_evidence_and_assignment(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    case = hr_with_case(client, t, assigned_analyst_id=str(t.user_id("BGV_ANALYST")))
    assert case["status"] == "DRAFT"
    assert re.fullmatch(rf"BGV-{date.today().year}-00001", case["case_reference"])
    assert case["assigned_hr"]["id"] == str(t.user_id("HR_RECRUITER"))  # defaults to creator
    assert case["assigned_analyst"]["id"] == str(t.user_id("BGV_ANALYST"))
    assert case["due_date"] == DUE and case["preliminary_outcome"] is None
    assert [e["document_type"] for e in case["required_evidence"]] == [
        "DEGREE_CERTIFICATE", "EXPERIENCE_LETTER", "IDENTITY_DOCUMENT",
    ]  # fmt: skip
    assert case["invitation"]["state"] == "NOT_SENT"
    assert set(case["allowed_actions"]) == {"edit_requirements", "invite", "assign", "cancel"}
    assert actions(owner_engine, case["id"]) == [
        "case.created", "case.requirements_set", "case.assigned",
    ]  # fmt: skip


def test_case_validation(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER", "AUDITOR"))
    login(client, t.email("HR_RECRUITER"))
    cand = create_candidate(client)
    past = (date.today() - timedelta(days=1)).isoformat()
    assert new_case(client, cand["id"], due_date=past).status_code == 422
    assert new_case(client, cand["id"], required_evidence=[]).status_code == 422
    # An auditor is not an analyst.
    r = new_case(client, cand["id"], assigned_analyst_id=str(t.user_id("AUDITOR")))
    assert r.status_code == 422 and r.json()["field"] == "assigned_analyst_id"


def test_cannot_use_another_tenants_candidate_or_staff(
    client: TestClient, make_client, make_tenant
) -> None:
    a, b = make_tenant(("HR_RECRUITER", "BGV_ANALYST")), make_tenant(("HR_RECRUITER",))
    login(client, a.email("HR_RECRUITER"))
    a_candidate = create_candidate(client)
    other = login(make_client(), b.email("HR_RECRUITER"))
    assert new_case(other, a_candidate["id"]).status_code == 404
    b_candidate = create_candidate(other)
    r = new_case(other, b_candidate["id"], assigned_analyst_id=str(a.user_id("BGV_ANALYST")))
    assert r.status_code == 422


@pytest.mark.parametrize("role", ["BGV_ANALYST", "AUDITOR"])
def test_analysts_and_auditors_cannot_create_cases(client: TestClient, make_tenant, role) -> None:
    t = make_tenant(("HR_RECRUITER", role))
    login(client, t.email("HR_RECRUITER"))
    cand = create_candidate(client)
    client.cookies.clear()
    login(client, t.email(role))
    assert new_case(client, cand["id"]).status_code == 403


# --- invitation -----------------------------------------------------------------------------


def test_invite_moves_to_invited_and_sends_single_use_link(
    app: FastAPI, client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "INVITED" and body["invitation"]["state"] == "SENT"
    assert set(body["allowed_actions"]) == {"resend_invitation", "assign", "cancel"}

    msg = notifier(app).sent[-1]
    assert msg.to == case["candidate"]["email"] and msg.kind == "case_invitation"
    token = re.search(r"/candidate/invitation/([A-Za-z0-9_-]+)", msg.body).group(1)  # type: ignore[union-attr]
    assert "preliminary background verification" in msg.body
    assert "does not replace authoritative verification" in msg.body

    with Session(owner_engine) as db:
        inv = db.execute(
            select(CaseInvitation).where(CaseInvitation.case_id == case["id"])
        ).scalar_one()
        assert inv.token_hash == token_digest(token)  # only the digest is stored
        assert token.encode() not in inv.token_hash
        audit_text = str(
            db.execute(select(AuditLog.details).where(AuditLog.case_id == case["id"])).all()
        )
    assert token not in audit_text
    assert actions(owner_engine, case["id"])[-4:] == [
        "invitation.created", "invitation.send_requested", "case.status_changed", "invitation.sent",
    ]  # fmt: skip


def test_resend_revokes_previous_invitation(
    app: FastAPI, client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    post(client, f"/api/v1/cases/{case['id']}/invite")
    r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 200 and r.json()["status"] == "INVITED"
    with Session(owner_engine) as db:
        invs = (
            db.execute(
                select(CaseInvitation)
                .where(CaseInvitation.case_id == case["id"])
                .order_by(CaseInvitation.created_at)
            )
            .scalars()
            .all()
        )
    assert len(invs) == 2
    assert invs[0].revoked_reason == "superseded" and invs[1].revoked_at is None
    assert len(notifier(app).sent) == 2
    assert "case.invitation_revoked" in actions(owner_engine, case["id"])


def test_requirements_only_editable_before_invitation(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    r = client.put(
        f"/api/v1/cases/{case['id']}/requirements",
        json={"required_evidence": ["IDENTITY_DOCUMENT", "PAYSLIP", "UAN_EPFO_EVIDENCE"]},
        headers=csrf_headers(client),
    )
    assert r.status_code == 200
    assert {e["document_type"] for e in r.json()["required_evidence"]} == {
        "IDENTITY_DOCUMENT", "PAYSLIP", "UAN_EPFO_EVIDENCE",
    }  # fmt: skip
    with Session(owner_engine) as db:
        details = (
            db.execute(
                select(AuditLog.details)
                .where(AuditLog.case_id == case["id"], AuditLog.action == "case.requirements_set")
                .order_by(AuditLog.seq.desc())
            )
            .scalars()
            .first()
        )
    assert details == {
        "added": ["PAYSLIP", "UAN_EPFO_EVIDENCE"],
        "removed": ["EXPERIENCE_LETTER", "DEGREE_CERTIFICATE"],
    }
    post(client, f"/api/v1/cases/{case['id']}/invite")
    r = client.put(
        f"/api/v1/cases/{case['id']}/requirements",
        json={"required_evidence": ["RESUME"]},
        headers=csrf_headers(client),
    )
    assert r.status_code == 409


# --- assignment -----------------------------------------------------------------------------


def test_reassign_and_unassign_analyst(client: TestClient, make_tenant, owner_engine) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    case = hr_with_case(client, t)
    analyst = str(t.user_id("BGV_ANALYST"))
    r = post(client, f"/api/v1/cases/{case['id']}/assign", {"assigned_analyst_id": analyst})
    assert r.json()["assigned_analyst"]["id"] == analyst
    r = post(client, f"/api/v1/cases/{case['id']}/assign", {"assigned_analyst_id": None})
    assert r.json()["assigned_analyst"] is None
    # No-op assignment produces no extra audit event.
    post(client, f"/api/v1/cases/{case['id']}/assign", {"assigned_analyst_id": None})
    assert actions(owner_engine, case["id"]).count("case.assigned") == 3  # create + 2 changes
    assert (
        post(client, f"/api/v1/cases/{case['id']}/assign", {"assigned_hr_id": None}).status_code
        == 422
    )


# --- cancellation ---------------------------------------------------------------------------


def test_cancel_requires_reason_revokes_invitation_and_is_terminal(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    post(client, f"/api/v1/cases/{case['id']}/invite")
    assert post(client, f"/api/v1/cases/{case['id']}/cancel", {"reason": "x"}).status_code == 422
    r = post(client, f"/api/v1/cases/{case['id']}/cancel", {"reason": "Position withdrawn"})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "CANCELLED"
    assert body["cancellation_reason"] == "Position withdrawn" and body["cancelled_at"]
    assert body["invitation"]["state"] == "REVOKED" and body["allowed_actions"] == []
    for path, payload in [("invite", None), ("cancel", {"reason": "again please"}),
                          ("assign", {"assigned_analyst_id": None})]:  # fmt: skip
        assert post(client, f"/api/v1/cases/{case['id']}/{path}", payload).status_code == 409
    assert actions(owner_engine, case["id"])[-2:] == ["case.status_changed", "case.cancelled"]


# --- ownership (ABAC) -----------------------------------------------------------------------


def test_other_hr_cannot_change_case_but_admin_can(
    client: TestClient, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER", "ADMIN"))
    case = hr_with_case(client, t)
    second = make_tenant(("HR_RECRUITER",), org=t)  # another HR recruiter, same organization
    other_hr = login(make_client(), second.email("HR_RECRUITER"))
    assert other_hr.get(f"/api/v1/cases/{case['id']}").json()["allowed_actions"] == []
    assert post(other_hr, f"/api/v1/cases/{case['id']}/invite").status_code == 403
    assert "authz.permission_denied" in actions(owner_engine, case["id"])

    admin = login(make_client(), t.email("ADMIN"))
    assert post(admin, f"/api/v1/cases/{case['id']}/invite").status_code == 200


def test_analyst_can_read_but_not_change(client: TestClient, make_client, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    case = hr_with_case(client, t)
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    detail = analyst.get(f"/api/v1/cases/{case['id']}")
    assert detail.status_code == 200 and detail.json()["allowed_actions"] == []
    assert (
        post(analyst, f"/api/v1/cases/{case['id']}/cancel", {"reason": "not allowed"}).status_code
        == 403
    )
    assert analyst.get("/api/v1/cases/options").status_code == 403


def test_cases_are_tenant_isolated(client: TestClient, make_client, make_tenant) -> None:
    a, b = make_tenant(("HR_RECRUITER",)), make_tenant(("HR_RECRUITER", "ADMIN"))
    case = hr_with_case(client, a)
    other = login(make_client(), b.email("ADMIN"))
    assert other.get(f"/api/v1/cases/{case['id']}").status_code == 404
    assert other.get(f"/api/v1/cases/{case['id']}/activity").status_code == 404
    assert (
        post(other, f"/api/v1/cases/{case['id']}/cancel", {"reason": "cross tenant"}).status_code
        == 404
    )
    assert other.get("/api/v1/cases").json()["items"] == []


# --- list, options, activity ----------------------------------------------------------------


def test_list_filters(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    first = hr_with_case(client, t)
    cand = create_candidate(client, full_name="Synthetic Filter Target")
    second = new_case(client, cand["id"]).json()
    post(client, f"/api/v1/cases/{second['id']}/invite")
    invited = client.get("/api/v1/cases?status=INVITED").json()["items"]
    assert [c["id"] for c in invited] == [second["id"]]
    assert [c["id"] for c in client.get("/api/v1/cases?q=filter target").json()["items"]] == [
        second["id"]
    ]
    mine = client.get("/api/v1/cases?assigned_to_me=true").json()["items"]
    assert {c["id"] for c in mine} == {first["id"], second["id"]}
    assert client.get("/api/v1/cases?status=VERIFIED").status_code == 422


def test_options_list_assignable_staff(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    login(client, t.email("HR_RECRUITER"))
    opts = client.get("/api/v1/cases/options").json()
    assert [a["id"] for a in opts["analysts"]] == [str(t.user_id("BGV_ANALYST"))]
    assert [h["id"] for h in opts["hr_recruiters"]] == [str(t.user_id("HR_RECRUITER"))]
    assert len(opts["evidence_types"]) == 9


def test_activity_timeline_lists_case_events_newest_first(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    client.get(f"/api/v1/cases/{case['id']}")  # views are audited but not shown on the timeline
    post(client, f"/api/v1/cases/{case['id']}/invite")
    items = client.get(f"/api/v1/cases/{case['id']}/activity").json()
    assert [i["action"] for i in items] == [
        "invitation.sent", "case.status_changed", "case.assigned", "case.requirements_set",
        "case.created",
    ]  # fmt: skip
    assert all(i["actor_name"] == "Synthetic Hr_Recruiter" for i in items)
    status = next(i for i in items if i["action"] == "case.status_changed")
    assert status["details"] == {"from": "DRAFT", "to": "INVITED"}


def test_activity_items_carry_the_staff_actor_roles(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    case = hr_with_case(client, t, assigned_analyst_id=str(t.user_id("BGV_ANALYST")))
    items = client.get(f"/api/v1/cases/{case['id']}/activity").json()
    created = next(i for i in items if i["action"] == "case.created")
    assert created["actor_type"] == "USER"
    assert created["actor_roles"] == ["HR_RECRUITER"]
    # Existing fields are unchanged (additive change only).
    assert {
        "id",
        "occurred_at",
        "action",
        "actor_type",
        "actor_name",
        "outcome",
        "details",
    } <= created.keys()
