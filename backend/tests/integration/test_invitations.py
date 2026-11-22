"""Candidate invitations end to end: creation, email delivery tracking, failure and retry,
duplicates, expiry, token states, authorization and the candidate opening the link.

Development capture (MemoryNotifier) and a real SMTP conversation (protocol fake) are both covered.
A development capture must never be reported as delivered to the candidate.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_candidate_portal import API, Portal, audit_rows, staff
from tests.integration.test_cases import hr_with_case, notifier, post
from tests.unit.test_production_adapters import MAILBOX, FakeSmtp, free_port, serve
from verifyai.core.notifications import (
    DeliveryReceipt,
    MemoryNotifier,
    NotificationDeliveryError,
    Notifier,
    OutboundMessage,
    SmtpNotifier,
)
from verifyai.core.security import token_digest
from verifyai.modules.cases.invitation_email import SUBJECT
from verifyai.modules.cases.models import BgvCase, Candidate, CaseInvitation

pytestmark = pytest.mark.integration

TOKEN_RE = re.compile(r"/candidate/invitation/([A-Za-z0-9_-]+)")


class CapturingFailingNotifier(Notifier):
    """The provider received the request but did not confirm it (e.g. dropped connection).
    Keeps the message so the test can try the link that was never confirmed as sent."""

    mode = "PROVIDER"

    def __init__(self) -> None:
        self.sent: list[OutboundMessage] = []

    def send(self, message: OutboundMessage) -> DeliveryReceipt:
        self.sent.append(message)
        raise NotificationDeliveryError("provider unavailable", reason="SMTPServerDisconnected")


def _token(message: OutboundMessage) -> str:
    match = TOKEN_RE.search(message.body)
    assert match
    return match.group(1)


def _invitations(owner_engine: Any, case_id: str) -> list[CaseInvitation]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(CaseInvitation)
                .where(CaseInvitation.case_id == case_id)
                .order_by(CaseInvitation.created_at, CaseInvitation.id)
            ).scalars()
        )


def _actions(owner_engine: Any, case_id: str) -> list[str]:
    return [r.action for r in audit_rows(owner_engine, case_id)]


def _accept(make_client: Any, token: str) -> Any:
    c: TestClient = make_client()
    return c.post(f"{API}/invitations/accept", json={"token": token})


def _set_candidate_email(owner_engine: Any, candidate_id: str, email: str) -> None:
    """Simulates legacy/imported data that bypassed API validation."""
    with Session(owner_engine) as db:
        db.execute(update(Candidate).where(Candidate.id == candidate_id).values(email=email))
        db.commit()


# --- valid invitation ------------------------------------------------------------------------


def test_valid_invitation_in_development_mode_is_captured_not_delivered(
    app: FastAPI, client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    assert client.get("/api/v1/cases/options").json()["email_mode"] == "DEVELOPMENT"

    r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "INVITED"
    inv_out = body["invitation"]
    assert inv_out["state"] == "SENT" and inv_out["sent_at"]
    # Development capture: explicitly NOT reported as delivered/accepted by a provider.
    assert inv_out["delivery_mode"] == "DEVELOPMENT"
    assert inv_out["delivery_status"] == "CAPTURED_DEV"

    msg = notifier(app).sent[-1]
    assert msg.subject == SUBJECT
    assert msg.to == case["candidate"]["email"]
    assert msg.body.startswith(f"Hello {case['candidate']['full_name']},")
    assert "Start Background Verification" in msg.body and msg.html
    assert "Start Background Verification</a>" in msg.html
    assert "does not replace authoritative verification" in msg.body
    assert "Invitation expires:" in msg.body
    # No case reference or BGV details in the email.
    assert case["case_reference"] not in msg.body and case["case_reference"] not in msg.html

    [inv] = _invitations(owner_engine, case["id"])
    token = _token(msg)
    assert inv.token_hash == token_digest(token) and token.encode() not in inv.token_hash
    assert inv.status == "SENT" and inv.delivery_status == "CAPTURED_DEV"
    assert inv.candidate_id is not None and str(inv.candidate_id) == case["candidate"]["id"]
    assert inv.sent_at is not None and inv.provider == "memory" and inv.provider_message_id
    assert inv.created_by is not None and inv.failure_code is None
    hours = (inv.expires_at - inv.created_at).total_seconds() / 3600
    assert 167.9 < hours <= 168.1  # default 7 days (VERIFYAI_CANDIDATE_INVITE_EXPIRY_HOURS)

    acts = _actions(owner_engine, case["id"])
    assert acts[-4:] == [
        "invitation.created", "invitation.send_requested", "case.status_changed",
        "invitation.sent",
    ]  # fmt: skip
    assert token not in str([r.details for r in audit_rows(owner_engine, case["id"])])


def test_valid_invitation_through_smtp_is_accepted_by_provider(
    app: FastAPI, client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    MAILBOX.clear()
    with serve(FakeSmtp) as port:
        app.state.notifier = SmtpNotifier(
            "127.0.0.1", port, "none", "VerifyAI <no-reply@verifyai.example.com>", None, None, 5
        )
        assert client.get("/api/v1/cases/options").json()["email_mode"] == "PROVIDER"
        r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 200, r.text
    inv_out = r.json()["invitation"]
    assert inv_out["delivery_mode"] == "PROVIDER"
    assert inv_out["delivery_status"] == "ACCEPTED_BY_PROVIDER"
    [mail] = MAILBOX
    assert case["candidate"]["email"] in mail["rcpt"][0]
    assert f"Subject: {SUBJECT}" in mail["data"]
    assert "multipart/alternative" in mail["data"] and "text/html" in mail["data"]
    [inv] = _invitations(owner_engine, case["id"])
    assert inv.provider == "smtp" and inv.provider_message_id
    assert inv.provider_message_id in mail["data"]  # the Message-ID the server accepted


# --- candidate email -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("email", "reason"),
    [("", "candidate_email_missing"), ("not-an-email", "candidate_email_invalid"),
     ("candidate@@synthetic.example.com", "candidate_email_invalid")],
)  # fmt: skip
def test_missing_or_invalid_candidate_email_is_refused_before_anything_is_created(
    app: FastAPI, client: TestClient, make_tenant, owner_engine, email: str, reason: str
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    _set_candidate_email(owner_engine, case["candidate"]["id"], email)
    r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 422 and r.json()["reason"] == reason
    assert client.get(f"/api/v1/cases/{case['id']}").json()["status"] == "DRAFT"
    assert _invitations(owner_engine, case["id"]) == []
    assert notifier(app).sent == []


def test_api_rejects_invalid_candidate_email_at_creation(client: TestClient, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    login(client, t.email("HR_RECRUITER"))
    r = client.post(
        "/api/v1/candidates",
        json={"full_name": "Synthetic Person", "email": "not-an-email"},
        headers=csrf_headers(client),
    )
    assert r.status_code == 422


# --- duplicates ------------------------------------------------------------------------------


def test_duplicate_invitation_supersedes_the_previous_link(
    app: FastAPI, client: TestClient, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    first = _token(notifier(app).sent[-1])
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    second = _token(notifier(app).sent[-1])

    invs = _invitations(owner_engine, case["id"])
    assert [i.status for i in invs] == ["REVOKED", "SENT"]  # exactly one live link
    assert "invitation.resent" in _actions(owner_engine, case["id"])
    old = _accept(make_client, first)
    assert old.status_code == 410 and old.json()["reason"] == "revoked"
    assert _accept(make_client, second).status_code == 200


def test_database_allows_only_one_live_invitation_per_case(
    client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    [inv] = _invitations(owner_engine, case["id"])
    with Session(owner_engine) as db, pytest.raises(IntegrityError):
        db.add(
            CaseInvitation(
                organization_id=inv.organization_id, case_id=inv.case_id,
                candidate_id=inv.candidate_id, token_hash=b"x" * 32,
                sent_to_email=inv.sent_to_email, expires_at=inv.expires_at,
                status="SENT", delivery_status="CAPTURED_DEV",
            )
        )  # fmt: skip
        db.commit()


# --- provider failure and retry --------------------------------------------------------------


def test_provider_failure_keeps_case_status_and_records_the_failure(
    app: FastAPI, client: TestClient, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    app.state.notifier = SmtpNotifier(
        "127.0.0.1", free_port(), "starttls", "no-reply@verifyai.example.com",
        "smtp-user", "synthetic-smtp-secret", 2,
    )  # fmt: skip
    r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 502
    problem = r.json()
    assert problem["type"].endswith("invitation_send_failed")
    assert problem["detail"].startswith("Invitation could not be sent.")
    # Nothing technical or secret reaches the user.
    for leaked in ("synthetic-smtp-secret", "smtp-user", "127.0.0.1", "ConnectionRefused"):
        assert leaked not in r.text

    detail = client.get(f"/api/v1/cases/{case['id']}").json()
    assert detail["status"] == "DRAFT"  # not INVITED
    assert detail["invitation"]["state"] == "SEND_FAILED"
    assert detail["invitation"]["delivery_status"] == "FAILED"
    assert "invite" in detail["allowed_actions"]  # retry is possible

    [inv] = _invitations(owner_engine, case["id"])
    assert inv.status == "SEND_FAILED" and inv.delivery_status == "FAILED"
    assert inv.failure_code and inv.sent_at is None
    rows = audit_rows(owner_engine, case["id"])
    failed = next(r for r in rows if r.action == "invitation.send_failed")
    assert failed.outcome == "FAILURE" and failed.details["failure_code"] == inv.failure_code
    acts = [r.action for r in rows]
    assert "invitation.sent" not in acts and "case.status_changed" not in acts
    assert "synthetic-smtp-secret" not in str([r.details for r in rows])


def test_retry_after_failure_sends_a_new_link_and_the_failed_one_is_unusable(
    app: FastAPI, client: TestClient, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    failing = CapturingFailingNotifier()
    app.state.notifier = failing
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 502
    unconfirmed = _token(failing.sent[-1])

    app.state.notifier = MemoryNotifier()
    r = post(client, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "INVITED" and r.json()["invitation"]["state"] == "SENT"
    good = _token(notifier(app).sent[-1])

    invs = _invitations(owner_engine, case["id"])
    assert [i.status for i in invs] == ["SEND_FAILED", "SENT"]
    resent = next(
        r for r in audit_rows(owner_engine, case["id"]) if r.action == "invitation.resent"
    )
    assert resent.details["retry_after_failure"] is True

    bad = _accept(make_client, unconfirmed)
    assert bad.status_code == 410 and bad.json()["reason"] == "revoked"
    assert _accept(make_client, good).status_code == 200


# --- expiry and token states -----------------------------------------------------------------


def test_invitation_expiration(
    app: FastAPI, client: TestClient, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    token = _token(notifier(app).sent[-1])
    with Session(owner_engine) as db:
        db.execute(
            update(CaseInvitation)
            .where(CaseInvitation.case_id == case["id"])
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()
    # Shown as expired to HR even before anyone uses the link.
    assert client.get(f"/api/v1/cases/{case['id']}").json()["invitation"]["state"] == "EXPIRED"

    r = _accept(make_client, token)
    assert r.status_code == 410 and r.json()["reason"] == "expired"
    [inv] = _invitations(owner_engine, case["id"])
    assert inv.status == "EXPIRED" and inv.accepted_at is None
    acts = _actions(owner_engine, case["id"])
    assert "invitation.opened" in acts and "invitation.expired" in acts

    # HR can send a fresh link.
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    assert _accept(make_client, _token(notifier(app).sent[-1])).status_code == 200


def test_invalid_token(make_client, owner_engine) -> None:
    assert _accept(make_client, "not-a-real-token").status_code == 422  # malformed
    for token in ("A" * 43, "not-a-real-token-but-the-right-length-xxxxxx"):
        r = _accept(make_client, token)  # well-formed but unknown
        assert r.status_code == 410 and r.json()["reason"] == "invalid"
    with Session(owner_engine) as db:
        rejected = db.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = 'candidate.invitation_rejected' "
                "AND details->>'reason' = 'invalid' AND details::text LIKE '%not-a-real-token%'"
            )
        ).scalar_one()
    assert rejected == 0  # raw tokens are never written to the audit log


def test_already_used_token(app: FastAPI, client: TestClient, make_client, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    token = _token(notifier(app).sent[-1])
    assert _accept(make_client, token).status_code == 200
    again = _accept(make_client, token)
    assert again.status_code == 410 and again.json()["reason"] == "already_used"


# --- authorization ---------------------------------------------------------------------------


def test_unauthorized_invitation_access(
    app: FastAPI, client: TestClient, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    case = hr_with_case(client, t)
    path = f"/api/v1/cases/{case['id']}/invite"

    anonymous: TestClient = make_client()
    assert anonymous.post(path).status_code in (401, 403)
    for role in ("BGV_ANALYST", "AUDITOR"):
        c = staff(make_client, t, role)
        assert post(c, path).status_code == 403
    other_hr = staff(make_client, make_tenant(("HR_RECRUITER",), org=t), "HR_RECRUITER")
    assert post(other_hr, path).status_code == 403  # same tenant, not assigned/creator
    other_tenant = staff(make_client, make_tenant(("HR_RECRUITER",)), "HR_RECRUITER")
    assert post(other_tenant, path).status_code == 404  # invisible across tenants

    # A candidate session is never a staff session.
    assert post(client, path).status_code == 200
    portal = Portal(make_client(), case, t, _token(notifier(app).sent[-1]))
    assert _accept_with(portal).status_code == 200
    assert portal.client.post(path, headers=portal.h()).status_code in (401, 403)

    assert len(_invitations(owner_engine, case["id"])) == 1
    with Session(owner_engine) as db:
        assert db.get(BgvCase, case["id"]).status == "CONSENT_PENDING"  # type: ignore[union-attr]


def _accept_with(portal: Portal) -> Any:
    return portal.client.post(f"{API}/invitations/accept", json={"token": portal.token})


# --- candidate opens the link ----------------------------------------------------------------


def test_successful_candidate_portal_opening(
    app: FastAPI, client: TestClient, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case = hr_with_case(client, t)
    assert post(client, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    portal = Portal(make_client(), case, t, _token(notifier(app).sent[-1]))
    r = _accept_with(portal)
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "CONSENT" and r.json()["status"] == "CONSENT_PENDING"
    assert portal.get("/me").json()["case_reference"] == case["case_reference"]

    [inv] = _invitations(owner_engine, case["id"])
    assert inv.status == "ACCEPTED" and inv.opened_at and inv.accepted_at
    rows = audit_rows(owner_engine, case["id"])
    acts = [r.action for r in rows]
    assert acts.index("invitation.opened") < acts.index("invitation.accepted")
    accepted = next(r for r in rows if r.action == "invitation.accepted")
    assert accepted.actor_type == "CANDIDATE"
    assert portal.token not in str([r.details for r in rows])

    detail = client.get(f"/api/v1/cases/{case['id']}").json()
    assert detail["invitation"]["state"] == "ACCEPTED"
    timeline = [i["action"] for i in client.get(f"/api/v1/cases/{case['id']}/activity").json()]
    assert "invitation.accepted" in timeline and "invitation.opened" not in timeline
