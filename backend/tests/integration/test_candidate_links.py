"""Generate Candidate Link: manually shared invitation links (no email).

Covers generation, reuse of the ACTIVE link, regenerate/revoke, the four link states (valid,
expired, revoked, already submitted), reusable acceptance until submission, authorization,
audit events and that the raw token is never stored or audited.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_candidate_portal import REQUIRED, Portal
from tests.integration.test_cases import actions, hr_with_case, post
from verifyai.core.security import token_digest
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.cases.models import CaseInvitation

pytestmark = pytest.mark.integration

API = "/api/v1"
URL_RE = re.compile(r"^http://[^/]+/candidate/invite/([A-Za-z0-9_-]{40,})$")


def _link(hr: TestClient, case_id: str, action: str = "") -> Any:
    path = f"{API}/cases/{case_id}/invitation-link" + (f"/{action}" if action else "")
    return post(hr, path)


def _token(body: dict[str, Any]) -> str:
    m = URL_RE.match(body["invitation_url"])
    assert m, body["invitation_url"]
    return m.group(1)


def _status(c: TestClient, token: str) -> dict[str, Any]:
    r = c.post(f"{API}/candidate/invitations/status", json={"token": token})
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def _rows(owner_engine: Any, case_id: str) -> list[CaseInvitation]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(CaseInvitation)
                .where(CaseInvitation.case_id == case_id)
                .order_by(CaseInvitation.created_at)
            ).scalars()
        )


@pytest.fixture
def hr_case(make_client: Any, make_tenant: Any) -> Any:
    def _make() -> tuple[TestClient, dict[str, Any], Any]:
        t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
        hr = make_client()
        case = hr_with_case(hr, t, required_evidence=REQUIRED)
        return hr, case, t

    return _make


def test_generate_returns_opaque_url_and_reuses_the_active_link(
    hr_case: Any, owner_engine: Any
) -> None:
    hr, case, _ = hr_case()
    first = _link(hr, case["id"])
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "ACTIVE" and body["channel"] == "MANUAL"
    token = _token(body)
    # The URL carries only the opaque token - no ids or candidate details.
    assert case["id"] not in body["invitation_url"]
    assert case["candidate"]["email"] not in body["invitation_url"]
    hours = (datetime.fromisoformat(body["expires_at"]) - datetime.now(UTC)).total_seconds() / 3600
    assert 167.5 < hours <= 168 and body["expiry_hours"] == 168
    # Generating again returns the same ACTIVE link instead of creating another.
    again = _link(hr, case["id"]).json()
    assert again["invitation_url"] == body["invitation_url"]
    assert (
        hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["invitation_url"]
        == (body["invitation_url"])
    )
    [row] = _rows(owner_engine, case["id"])
    assert row.token_hash == token_digest(token) and row.status == "ACTIVE"
    assert row.sent_to_email is None and row.delivery_mode == "MANUAL" and row.reusable
    assert token.encode() not in (row.token_ciphertext or b"")  # stored encrypted, not plain
    # Generating moves a draft case to INVITED (no email involved).
    assert hr.get(f"{API}/cases/{case['id']}").json()["status"] == "INVITED"


def test_valid_link_can_be_reopened_until_submission(
    hr_case: Any, make_client: Any, owner_engine: Any
) -> None:
    hr, case, t = hr_case()
    token = _token(_link(hr, case["id"]).json())
    anon = make_client()
    st = _status(anon, token)
    assert st["state"] == "VALID" and st["organization_name"] and st["expires_at"]
    assert set(st) == {"state", "message", "organization_name", "expires_at"}  # nothing more

    first = Portal(make_client(), case, t, token)
    assert first.client.post(f"{API}/candidate/invitations/accept",
                             json={"token": token}).status_code == 200  # fmt: skip
    assert first.consent().status_code == 201
    # The same link opens again (e.g. another device); the earlier session ends.
    second = Portal(make_client(), case, t, token)
    r = second.client.post(f"{API}/candidate/invitations/accept", json={"token": token})
    assert r.status_code == 200, r.text
    assert first.get("/me").status_code == 401
    assert second.get("/me").json()["stage"] == "INFORMATION"

    second.complete_information()
    second.upload_required()
    assert second.post("/submit").status_code == 200
    # Submitted: the link is closed and says so.
    st = _status(make_client(), token)
    assert st["state"] == "ALREADY_SUBMITTED"
    assert st["message"] == "This background verification information has already been submitted."
    r = make_client().post(f"{API}/candidate/invitations/accept", json={"token": token})
    assert r.status_code == 410 and r.json()["reason"] == "already_submitted"
    [row] = _rows(owner_engine, case["id"])
    assert row.status == "USED" and row.used_at and row.token_ciphertext is None
    assert hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["status"] == "USED"

    acts = actions(owner_engine, case["id"])
    for a in ("invitation.created", "invitation.opened", "invitation.accepted", "consent.given",
              "candidate.submitted", "invitation.used"):  # fmt: skip
        assert a in acts


def test_expired_link(hr_case: Any, make_client: Any, owner_engine: Any) -> None:
    hr, case, _ = hr_case()
    token = _token(_link(hr, case["id"]).json())
    with Session(owner_engine) as db:  # simulate time passing
        db.execute(
            update(CaseInvitation)
            .where(CaseInvitation.case_id == case["id"])
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()
    st = _status(make_client(), token)
    assert st["state"] == "EXPIRED" and st["message"] == (
        "This invitation link has expired. Please contact the HR/BGV team for a new invitation."
    )
    r = make_client().post(f"{API}/candidate/invitations/accept", json={"token": token})
    assert r.status_code == 410 and r.json()["reason"] == "expired"
    view = hr.get(f"{API}/cases/{case['id']}/invitation-link").json()
    assert view["status"] == "EXPIRED" and view["invitation_url"] is None
    # Generating after expiry creates a fresh link.
    fresh = _link(hr, case["id"]).json()
    assert fresh["status"] == "ACTIVE" and _token(fresh) != token


def test_revoked_and_regenerated_links(hr_case: Any, make_client: Any, owner_engine: Any) -> None:
    hr, case, t = hr_case()
    old = _token(_link(hr, case["id"]).json())
    portal = Portal(make_client(), case, t, old)
    assert portal.client.post(f"{API}/candidate/invitations/accept",
                              json={"token": old}).status_code == 200  # fmt: skip

    regen = _link(hr, case["id"], "regenerate")
    assert regen.status_code == 200, regen.text
    new = _token(regen.json())
    assert new != old
    assert _status(make_client(), old)["state"] == "REVOKED"
    assert portal.get("/me").status_code == 401  # sessions from the old link end
    assert _status(make_client(), new)["state"] == "VALID"

    revoked = _link(hr, case["id"], "revoke")
    assert revoked.status_code == 200 and revoked.json()["status"] == "REVOKED"
    assert revoked.json()["invitation_url"] is None
    st = _status(make_client(), new)
    assert st["state"] == "REVOKED"
    assert (
        st["message"] == "This invitation link is no longer active. Please contact the HR/BGV team."
    )
    assert _link(hr, case["id"], "revoke").status_code == 409  # nothing left to revoke

    acts = actions(owner_engine, case["id"])
    assert "invitation.regenerated" in acts and "invitation.revoked" in acts
    assert all(r.token_ciphertext is None for r in _rows(owner_engine, case["id"]))


def test_invalid_link(make_client: Any) -> None:
    st = _status(make_client(), "x" * 43)
    assert st == {"state": "INVALID", "message": "This invitation link is invalid.",
                  "organization_name": None, "expires_at": None}  # fmt: skip
    # Malformed tokens are rejected before any lookup.
    r = make_client().post(f"{API}/candidate/invitations/status", json={"token": "1; drop"})
    assert r.status_code == 422


def test_only_case_managers_can_manage_links(hr_case: Any, make_client: Any, make_tenant: Any
                                             ) -> None:  # fmt: skip
    hr, case, t = hr_case()
    for role in ("BGV_ANALYST", "AUDITOR"):
        c = login(make_client(), t.email(role))
        assert c.get(f"{API}/cases/{case['id']}/invitation-link").status_code == 403
        assert _link(c, case["id"]).status_code == 403
    admin = login(make_client(), t.email("ADMIN"))
    assert _link(admin, case["id"]).status_code == 200
    other = make_tenant(("HR_RECRUITER",))
    outsider = login(make_client(), other.email("HR_RECRUITER"))
    assert _link(outsider, case["id"]).status_code == 404
    # Another HR recruiter in the same organization who does not own the case is denied.
    peer = make_tenant(("HR_RECRUITER",), org=t)
    peer_c = login(make_client(), peer.email("HR_RECRUITER"))
    assert _link(peer_c, case["id"], "revoke").status_code == 403
    assert make_client().get(f"{API}/cases/{case['id']}/invitation-link").status_code == 401
    # CSRF is required for the unsafe operations.
    r = hr.post(f"{API}/cases/{case['id']}/invitation-link/regenerate")
    assert r.status_code == 403
    assert hr.post(f"{API}/cases/{case['id']}/invitation-link/regenerate",
                   headers=csrf_headers(hr)).status_code == 200  # fmt: skip


def test_raw_token_is_never_audited(hr_case: Any, make_client: Any, owner_engine: Any) -> None:
    hr, case, _ = hr_case()
    token = _token(_link(hr, case["id"]).json())
    _status(make_client(), token)
    _link(hr, case["id"], "regenerate")
    with Session(owner_engine) as db:
        details = db.execute(
            select(AuditLog.details).where(AuditLog.case_id == case["id"])
        ).scalars()
        dumped = json.dumps(list(details), default=str)
    assert token not in dumped


def test_links_cannot_be_generated_after_submission_or_cancellation(hr_case: Any) -> None:
    hr, case, _ = hr_case()
    assert post(hr, f"{API}/cases/{case['id']}/cancel", {"reason": "Synthetic: withdrawn"}
                ).status_code == 200  # fmt: skip
    r = _link(hr, case["id"])
    assert r.status_code == 409
    assert hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["can_generate"] is False


def test_emailed_invitations_still_work(app: FastAPI, hr_case: Any) -> None:
    hr, case, _ = hr_case()
    r = post(hr, f"{API}/cases/{case['id']}/invite")
    assert r.status_code == 200 and r.json()["invitation"]["state"] == "SENT"
    view = hr.get(f"{API}/cases/{case['id']}/invitation-link").json()
    assert view["status"] == "ACTIVE" and view["channel"] == "EMAIL"
    assert view["invitation_url"] is None  # emailed links are never shown
    # Generating a manual link replaces the emailed one.
    manual = _link(hr, case["id"]).json()
    assert manual["channel"] == "MANUAL" and manual["invitation_url"]
