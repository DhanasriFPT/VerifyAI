"""Organization registration, login/logout, password reset, staff invitations, user management,
role permissions and organization isolation for self-registered organizations."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text, update
from sqlalchemy.orm import Session

from tests.conftest import TEST_PASSWORD, csrf_headers, login
from tests.integration.test_candidates import create as create_candidate
from tests.integration.test_cases import new_case
from verifyai.core.notifications import MemoryNotifier, OutboundMessage
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.core.security import token_digest
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.identity.models import AuthSession, Organization, User, UserActionToken

pytestmark = pytest.mark.integration

NEW_PASSWORD = "Brand-New-Synthetic-Pass-9"
REGISTER = "/api/v1/auth/register-organization"


def _domain() -> str:
    return f"org-{uuid.uuid4().hex[:10]}.example.com"


def _register_body(domain: str | None = None, **overrides: Any) -> dict[str, Any]:
    domain = domain or _domain()
    body: dict[str, Any] = {
        "organization_name": "Synthetic Registered Org",
        "company_domain": domain,
        "admin_name": "Synthetic Org Admin",
        "work_email": f"admin@{domain}",
        "password": TEST_PASSWORD,
    }
    body.update(overrides)
    return body


def register(client: TestClient, **overrides: Any) -> dict[str, Any]:
    body = _register_body(**overrides)
    r = client.post(REGISTER, json=body)
    assert r.status_code == 201, r.text
    return {"body": body, "me": r.json()}


def notifier(app: FastAPI) -> MemoryNotifier:
    n = app.state.notifier
    assert isinstance(n, MemoryNotifier)
    return n


def link_token(message: OutboundMessage) -> str:
    match = re.search(r"#token=([A-Za-z0-9_\-]+)", message.body)
    assert match, "no token link in message"
    return match.group(1)


def post(client: TestClient, url: str, body: dict[str, Any] | None = None) -> Any:
    return client.post(url, json=body or {}, headers=csrf_headers(client))


def invite(client: TestClient, email: str | None = None, **overrides: Any) -> Any:
    body: dict[str, Any] = {
        "email": email or f"hr.{uuid.uuid4().hex[:8]}@synthetic.example.com",
        "full_name": "Synthetic Invited HR",
    }
    body.update(overrides)
    return post(client, "/api/v1/users/invitations", body)


def invited_hr(app: FastAPI, client: TestClient) -> tuple[dict[str, Any], str]:
    r = invite(client)
    assert r.status_code == 201, r.text
    return r.json(), link_token(notifier(app).sent[-1])


def accept(client: TestClient, token: str, password: str = NEW_PASSWORD) -> Any:
    return client.post(
        "/api/v1/auth/invitations/accept", json={"token": token, "password": password}
    )


def _actions(owner_engine: Engine, org_id: object) -> list[str]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(AuditLog.action)
                .where(AuditLog.organization_id == org_id)
                .order_by(AuditLog.seq)
            ).scalars()
        )


# --- registration ---------------------------------------------------------------------------


def test_registration_creates_org_and_signs_in_first_user_as_admin(
    client: TestClient, owner_engine: Engine
) -> None:
    reg = register(client)
    me = reg["me"]
    assert me["roles"] == ["ADMIN"]
    assert "users:manage" in me["permissions"]
    assert me["organization"]["name"] == "Synthetic Registered Org"
    assert client.cookies.get("verifyai_session") and client.cookies.get("verifyai_csrf")
    assert client.get("/api/v1/auth/me").json()["user"]["email"] == reg["body"]["work_email"]

    with Session(owner_engine) as db:
        org = db.get(Organization, uuid.UUID(me["organization"]["id"]))
        user = db.get(User, uuid.UUID(me["user"]["id"]))
    assert org is not None and org.domain == reg["body"]["company_domain"]
    assert user is not None and user.status == "ACTIVE"
    # Never stored in plain text: Argon2id hash only.
    assert user.password_hash and user.password_hash.startswith("$argon2id$")
    assert TEST_PASSWORD not in user.password_hash
    assert "organization.registered" in _actions(owner_engine, org.id)


@pytest.mark.parametrize("role", ["ADMIN", "HR_RECRUITER", "BGV_ANALYST"])
def test_public_registration_cannot_choose_a_role(client: TestClient, role: str) -> None:
    for field in ("role", "roles"):
        r = client.post(REGISTER, json=_register_body(**{field: role}))
        assert r.status_code == 422, r.text
    assert not client.cookies.get("verifyai_session")


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "short"},
        {"company_domain": "not a domain"},
        {"work_email": "someone@another-company.example.org"},
        {"work_email": "not-an-email"},
        {"organization_name": "  "},
        {"admin_name": ""},
    ],
)
def test_registration_validation(client: TestClient, overrides: dict[str, Any]) -> None:
    r = client.post(REGISTER, json=_register_body(**overrides))
    assert r.status_code == 422
    assert TEST_PASSWORD not in r.text  # submitted values are never echoed


def test_registration_normalizes_domain_and_accepts_subdomain_email(client: TestClient) -> None:
    domain = _domain()
    reg = register(
        client,
        domain=f"https://www.{domain.upper()}/about",
        work_email=f"admin@hr.{domain}",
    )
    assert reg["me"]["roles"] == ["ADMIN"]


def test_duplicate_domain_and_existing_email_are_rejected(
    client: TestClient, make_client, make_tenant
) -> None:
    domain = _domain()
    register(client, domain=domain)
    r = make_client().post(REGISTER, json=_register_body(domain, work_email=f"x@{domain}"))
    assert r.status_code == 409 and r.json()["field"] == "company_domain"

    existing = make_tenant(("ADMIN",)).email("ADMIN")
    other_domain = existing.split("@", 1)[1]
    r = make_client().post(REGISTER, json=_register_body(other_domain, work_email=existing))
    assert r.status_code == 409 and r.json()["field"] == "work_email"


def test_registration_is_rate_limited(app: FastAPI, client: TestClient) -> None:
    app.state.registration_limiter = SlidingWindowLimiter(1, 60)
    register(client)
    assert client.post(REGISTER, json=_register_body()).status_code == 429


def test_registered_admin_can_logout_and_login_again(client: TestClient, make_client) -> None:
    reg = register(client)
    assert post(client, "/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    other = make_client()
    login(other, reg["body"]["work_email"])
    assert other.get("/api/v1/auth/me").json()["roles"] == ["ADMIN"]


# --- password reset -------------------------------------------------------------------------


def test_forgot_password_answers_identically_for_unknown_and_known_accounts(
    app: FastAPI, client: TestClient, make_tenant
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    sent_before = len(notifier(app).sent)
    unknown = client.post("/api/v1/auth/password/forgot", json={"email": "nobody@nowhere.example"})
    known = client.post("/api/v1/auth/password/forgot", json={"email": t.email("HR_RECRUITER")})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()
    sent = notifier(app).sent[sent_before:]
    assert [m.to for m in sent] == [t.email("HR_RECRUITER")]
    assert sent[0].kind == "password_reset" and "/reset-password#token=" in sent[0].body


def test_password_reset_changes_password_revokes_sessions_and_is_single_use(
    app: FastAPI, client: TestClient, make_client, make_tenant, owner_engine: Engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    email = t.email("HR_RECRUITER")
    signed_in = login(make_client(), email)
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    token = link_token(notifier(app).sent[-1])

    reset = {"token": token, "password": NEW_PASSWORD}
    r = client.post("/api/v1/auth/password/reset", json=reset)
    assert r.status_code == 200, r.text
    assert signed_in.get("/api/v1/auth/me").status_code == 401  # old sessions revoked

    old = make_client().post("/api/v1/auth/login", json={"email": email, "password": TEST_PASSWORD})
    assert old.status_code == 401
    login(make_client(), email, NEW_PASSWORD)

    again = client.post("/api/v1/auth/password/reset", json=reset)
    assert again.status_code == 410 and again.json()["reason"] == "already_used"
    actions = _actions(owner_engine, t.org_id)
    assert "auth.password_reset_requested" in actions
    assert "auth.password_reset_completed" in actions
    with Session(owner_engine) as db:
        stored = db.execute(
            select(UserActionToken).where(UserActionToken.token_hash == token_digest(token))
        ).scalar_one()
    assert stored.consumed_at is not None  # only the digest is stored, never the raw token


def test_expired_reset_token_is_rejected(
    app: FastAPI, client: TestClient, make_tenant, owner_engine: Engine
) -> None:
    t = make_tenant(("ADMIN",))
    client.post("/api/v1/auth/password/forgot", json={"email": t.email("ADMIN")})
    token = link_token(notifier(app).sent[-1])
    _expire(owner_engine, token)
    r = client.post("/api/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD})
    assert r.status_code == 410 and r.json()["reason"] == "expired"
    login(client, t.email("ADMIN"))  # password unchanged


def test_reset_rejects_unknown_token_and_weak_password(client: TestClient) -> None:
    r = client.post(
        "/api/v1/auth/password/reset", json={"token": "x" * 43, "password": NEW_PASSWORD}
    )
    assert r.status_code == 410 and r.json()["reason"] == "invalid"
    weak = client.post("/api/v1/auth/password/reset", json={"token": "x" * 43, "password": "a"})
    assert weak.status_code == 422


def _expire(owner_engine: Engine, token: str) -> None:
    with Session(owner_engine) as db:
        db.execute(
            update(UserActionToken)
            .where(UserActionToken.token_hash == token_digest(token))
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()


# --- staff invitations ----------------------------------------------------------------------


def test_admin_invites_hr_who_activates_and_signs_in_with_hr_role(
    app: FastAPI, client: TestClient, make_client, owner_engine: Engine
) -> None:
    reg = register(client)
    invitation, token = invited_hr(app, client)
    user = invitation["user"]
    assert user["status"] == "INVITED" and user["roles"] == ["HR_RECRUITER"]
    assert invitation["delivery_mode"] == "DEVELOPMENT"
    assert user["invitation_expires_at"]
    message = notifier(app).sent[-1]
    assert message.kind == "staff_invitation" and message.to == user["email"]
    assert "/activate-account#token=" in message.body

    # Not usable before activation (no password yet).
    pre = make_client().post(
        "/api/v1/auth/login", json={"email": user["email"], "password": NEW_PASSWORD}
    )
    assert pre.status_code == 401

    r = accept(make_client(), token)
    assert r.status_code == 200, r.text
    hr = login(make_client(), user["email"], NEW_PASSWORD)
    me = hr.get("/api/v1/auth/me").json()
    assert me["roles"] == ["HR_RECRUITER"]
    assert me["organization"]["id"] == reg["me"]["organization"]["id"]

    reused = accept(make_client(), token, "Yet-Another-Synthetic-Pass-1")
    assert reused.status_code == 410 and reused.json()["reason"] == "already_used"
    actions = _actions(owner_engine, uuid.UUID(reg["me"]["organization"]["id"]))
    assert {"user.invited", "user.invitation_accepted"} <= set(actions)


def test_expired_invitation_cannot_be_used(
    app: FastAPI, client: TestClient, make_client, owner_engine: Engine
) -> None:
    register(client)
    invitation, token = invited_hr(app, client)
    _expire(owner_engine, token)
    r = accept(make_client(), token)
    assert r.status_code == 410 and r.json()["reason"] == "expired"
    status = client.get(f"/api/v1/users/{invitation['user']['id']}").json()["status"]
    assert status == "INVITED"


def test_resend_supersedes_previous_invitation_link(
    app: FastAPI, client: TestClient, make_client
) -> None:
    register(client)
    invitation, first = invited_hr(app, client)
    r = post(client, f"/api/v1/users/{invitation['user']['id']}/invitation/resend")
    assert r.status_code == 200, r.text
    second = link_token(notifier(app).sent[-1])
    assert second != first
    assert accept(make_client(), first).json()["reason"] == "revoked"
    assert accept(make_client(), second).status_code == 200
    again = post(client, f"/api/v1/users/{invitation['user']['id']}/invitation/resend")
    assert again.status_code == 409  # already active


def test_reset_token_cannot_be_used_as_invitation_and_vice_versa(
    app: FastAPI, client: TestClient, make_client
) -> None:
    register(client)
    _, invite_token = invited_hr(app, client)
    r = make_client().post(
        "/api/v1/auth/password/reset", json={"token": invite_token, "password": NEW_PASSWORD}
    )
    assert r.status_code == 410 and r.json()["reason"] == "invalid"


@pytest.mark.parametrize("role", ["ADMIN", "CANDIDATE", "SUPERUSER"])
def test_admin_cannot_invite_admin_or_candidate_roles(client: TestClient, role: str) -> None:
    register(client)
    assert invite(client, role=role).status_code == 422


def test_invite_existing_email_conflicts(client: TestClient, make_tenant) -> None:
    other = make_tenant(("ADMIN",))
    register(client)
    r = invite(client, email=other.email("ADMIN"))
    assert r.status_code == 409


# --- permissions ----------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["HR_RECRUITER", "BGV_ANALYST", "AUDITOR"])
def test_only_admins_manage_users(client: TestClient, make_tenant, role: str) -> None:
    t = make_tenant(("ADMIN", role))
    login(client, t.email(role))
    assert invite(client).status_code == 403
    target = t.user_id("ADMIN")
    assert post(client, f"/api/v1/users/{target}/disable").status_code == 403
    assert post(client, f"/api/v1/users/{target}/enable").status_code == 403
    assert post(client, f"/api/v1/users/{target}/invitation/resend").status_code == 403


def test_unauthenticated_and_csrf_less_management_calls_are_rejected(
    client: TestClient, make_tenant
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    assert client.post("/api/v1/users/invitations", json={}).status_code == 401
    login(client, t.email("ADMIN"))
    no_csrf = client.post(f"/api/v1/users/{t.user_id('HR_RECRUITER')}/disable", json={})
    assert no_csrf.status_code == 403 and no_csrf.json()["type"].endswith("csrf_failed")


def test_invited_hr_can_create_candidate_case_and_invite_candidate(
    app: FastAPI, client: TestClient, make_client
) -> None:
    register(client)
    invitation, token = invited_hr(app, client)
    accept(make_client(), token)
    hr = login(make_client(), invitation["user"]["email"], NEW_PASSWORD)
    candidate = create_candidate(hr)
    case = new_case(hr, candidate["id"])
    assert case.status_code == 201, case.text
    sent = post(hr, f"/api/v1/cases/{case.json()['id']}/invite")
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "INVITED"
    # HR still cannot reach analyst-only work areas or user management.
    assert hr.get("/api/v1/users").status_code == 403
    assert hr.get("/api/v1/audit-logs").status_code == 403


# --- disable / enable -----------------------------------------------------------------------


def test_disable_revokes_access_and_enable_restores_it(
    client: TestClient, make_client, make_tenant
) -> None:
    t = make_tenant(("ADMIN", "HR_RECRUITER"))
    hr_session = login(make_client(), t.email("HR_RECRUITER"))
    login(client, t.email("ADMIN"))
    hr_id = t.user_id("HR_RECRUITER")

    r = post(client, f"/api/v1/users/{hr_id}/disable")
    assert r.status_code == 200 and r.json()["status"] == "DISABLED"
    assert hr_session.get("/api/v1/auth/me").status_code == 401
    blocked = make_client().post(
        "/api/v1/auth/login", json={"email": t.email("HR_RECRUITER"), "password": TEST_PASSWORD}
    )
    assert blocked.status_code == 401

    r = post(client, f"/api/v1/users/{hr_id}/enable")
    assert r.status_code == 200 and r.json()["status"] == "ACTIVE"
    login(make_client(), t.email("HR_RECRUITER"))


def test_admin_cannot_disable_self_but_can_disable_another_admin(
    client: TestClient, make_client, make_tenant
) -> None:
    t = make_tenant(("ADMIN",))
    second = make_tenant(("ADMIN",), org=t)  # a second admin in the same organization
    login(client, t.email("ADMIN"))
    own = post(client, f"/api/v1/users/{t.user_id('ADMIN')}/disable")
    assert own.status_code == 409 and "your own account" in own.json()["detail"]
    assert post(client, f"/api/v1/users/{second.user_id('ADMIN')}/disable").status_code == 200


def test_disabled_invitee_cannot_activate(app: FastAPI, client: TestClient, make_client) -> None:
    register(client)
    invitation, token = invited_hr(app, client)
    assert post(client, f"/api/v1/users/{invitation['user']['id']}/disable").status_code == 200
    r = accept(make_client(), token)
    assert r.status_code == 410 and r.json()["reason"] == "revoked"
    enabled = post(client, f"/api/v1/users/{invitation['user']['id']}/enable").json()
    assert enabled["status"] == "INVITED"  # never set a password: needs a new invitation


# --- organization isolation -----------------------------------------------------------------


def test_registered_organizations_are_isolated(
    app: FastAPI, client: TestClient, make_client
) -> None:
    register(client)  # organization A
    invitation, token = invited_hr(app, client)
    accept(make_client(), token)
    hr_a = login(make_client(), invitation["user"]["email"], NEW_PASSWORD)
    candidate = create_candidate(hr_a)
    case = new_case(hr_a, candidate["id"]).json()

    admin_b = make_client()
    register(admin_b)  # organization B
    assert admin_b.get(f"/api/v1/cases/{case['id']}").status_code == 404
    assert admin_b.get(f"/api/v1/candidates/{candidate['id']}").status_code == 404
    assert case["id"] not in {c["id"] for c in admin_b.get("/api/v1/cases").json()["items"]}
    assert candidate["id"] not in {
        c["id"] for c in admin_b.get("/api/v1/candidates").json()["items"]
    }
    users_b = {u["email"] for u in admin_b.get("/api/v1/users?limit=100").json()["items"]}
    assert invitation["user"]["email"] not in users_b
    # Organization A's users cannot be managed from organization B.
    a_user = invitation["user"]["id"]
    assert admin_b.get(f"/api/v1/users/{a_user}").status_code == 404
    assert post(admin_b, f"/api/v1/users/{a_user}/disable").status_code == 404
    assert post(admin_b, f"/api/v1/users/{a_user}/invitation/resend").status_code == 404


def test_invitation_tokens_are_rls_isolated(
    app: FastAPI, client: TestClient, app_engine: Engine
) -> None:
    reg = register(client)
    invited_hr(app, client)
    org_a = reg["me"]["organization"]["id"]
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(uuid.uuid4())})
        rows = conn.execute(
            text("SELECT count(*) FROM user_action_tokens WHERE organization_id = :o"),
            {"o": org_a},
        ).scalar_one()
    assert rows == 0


def test_session_rows_exist_only_for_own_org(client: TestClient, owner_engine: Engine) -> None:
    reg = register(client)
    with Session(owner_engine) as db:
        sessions = list(
            db.execute(
                select(AuthSession).where(AuthSession.user_id == uuid.UUID(reg["me"]["user"]["id"]))
            ).scalars()
        )
    assert len(sessions) == 1
    assert str(sessions[0].organization_id) == reg["me"]["organization"]["id"]
