"""Invitation email content and the development / SMTP email adapters' delivery receipts."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from email import message_from_bytes
from pathlib import Path

import pytest

from tests.unit.test_production_adapters import MAILBOX, FakeSmtp, serve
from verifyai.cli import show_dev_mailbox
from verifyai.core.notifications import (
    FileMailboxNotifier,
    MemoryNotifier,
    NotificationDeliveryError,
    OutboundMessage,
    SmtpNotifier,
)
from verifyai.modules.cases.invitation_email import STEPS, SUBJECT, invitation_message

LINK = "https://app.example/candidate/invitation/SyntheticToken_123"
EXPIRES = datetime(2026, 11, 22, 10, 30, tzinfo=UTC)


def _msg(
    name: str = "Synthetic Candidate", org: str = "Example Org (Synthetic)"
) -> OutboundMessage:
    return invitation_message(
        to="synthetic.candidate@synthetic-candidate.example.com",
        candidate_name=name, organization_name=org, link=LINK, expires_at=EXPIRES,
    )  # fmt: skip


def test_template_has_the_required_wording() -> None:
    m = _msg()
    assert (
        m.subject
        == SUBJECT
        == ("Action Required: Complete Your Preliminary Background Verification")
    )
    body: str = m.body
    assert body.startswith("Hello Synthetic Candidate,")
    assert "Example Org (Synthetic) has invited you to complete the preliminary background" in body
    assert f"Start Background Verification: {LINK}" in body
    for i, step in enumerate(STEPS, start=1):
        assert f"{i}. {step}" in body
    assert "It does not replace authoritative verification by employers" in body
    assert "Invitation expires:\n22 November 2026, 10:30 UTC" in body
    assert "If you were not expecting this request, do not use the link" in body
    assert body.rstrip().endswith("Regards,\nVerifyAI")


def test_template_contains_no_sensitive_data_and_escapes_html() -> None:
    m = _msg(name='<script>alert("x")</script>', org="A & B <Org>")
    html: str = m.html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "A &amp; B &lt;Org&gt;" in html
    assert f'href="{LINK}"' in html
    combined = (m.body + html).lower()
    for word in ("uan", "aadhaar", "passport", "password", "pan card", "bgv-20"):
        assert word not in combined
    # The link itself carries only the opaque token.
    assert LINK.rsplit("/", 1)[-1] == "SyntheticToken_123"


def test_memory_and_file_mailbox_report_development_capture(tmp_path: Path) -> None:
    m = _msg()
    receipt = MemoryNotifier().send(m)
    assert receipt.mode == "DEVELOPMENT" and receipt.provider == "memory"

    notifier = FileMailboxNotifier(tmp_path)
    assert notifier.mode == "DEVELOPMENT"
    receipt = notifier.send(m)
    assert receipt.mode == "DEVELOPMENT" and receipt.provider == "dev-mailbox"
    [js] = list(tmp_path.glob("*.json"))
    [eml] = list(tmp_path.glob("*.eml"))
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["delivered_to_recipient"] is False and data["message_id"] == receipt.message_id
    parsed = message_from_bytes(eml.read_bytes())
    assert parsed["Subject"] == SUBJECT and parsed["Message-ID"] == receipt.message_id
    assert parsed.is_multipart()  # plain text + HTML, opens in any mail client


def test_dev_mailbox_cli_shows_captured_messages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    FileMailboxNotifier(tmp_path).send(_msg())
    show_dev_mailbox(tmp_path, "SYNTHETIC.candidate@synthetic-candidate.example.com", 5)
    out = capsys.readouterr().out
    assert "Email mode: DEVELOPMENT" in out and "not delivered" in out
    assert SUBJECT in out and LINK in out and ".eml" in out
    show_dev_mailbox(tmp_path, "someone.else@synthetic-candidate.example.com", 5)
    assert "No captured messages" in capsys.readouterr().out


def test_smtp_receipt_is_provider_acceptance_with_message_id() -> None:
    MAILBOX.clear()
    with serve(FakeSmtp) as port:
        n = SmtpNotifier(
            "127.0.0.1", port, "none", "VerifyAI <no-reply@verifyai.example.com>", None, None, 5
        )
        assert n.mode == "PROVIDER"
        receipt = n.send(_msg())
    assert receipt.mode == "PROVIDER" and receipt.provider == "smtp"
    assert receipt.message_id.endswith("@verifyai.example.com>")
    assert receipt.message_id in MAILBOX[0]["data"]


def test_smtp_refused_recipient_is_a_failure_with_internal_reason() -> None:
    handler = type("H", (FakeSmtp,), {"reject_rcpt": True})
    with serve(handler) as port, pytest.raises(NotificationDeliveryError) as err:
        SmtpNotifier(
            "127.0.0.1", port, "none", "no-reply@verifyai.example.com", None, None, 5
        ).send(_msg())
    assert err.value.reason == "SMTPRecipientsRefused"
    assert "SMTPRecipientsRefused" not in err.value.detail
