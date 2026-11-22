"""Outbound candidate/staff messages behind a provider-neutral interface.

Message bodies may contain single-use links, so they are never logged. Only the masked recipient
and the message kind are logged.

Every ``send`` returns a :class:`DeliveryReceipt`. Its ``mode`` says whether the message was
handed to a real mail provider (``PROVIDER``) or only captured locally (``DEVELOPMENT``). A
development capture is never a delivery to the recipient's mailbox and must not be shown as one.
"""

from __future__ import annotations

import json
import logging
import smtplib
import ssl
import uuid
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Literal

from verifyai.core.config import Settings
from verifyai.core.errors import AppError
from verifyai.core.masking import mask_email

logger = logging.getLogger("verifyai.notifications")

DeliveryMode = Literal["DEVELOPMENT", "PROVIDER"]


@dataclass(frozen=True)
class OutboundMessage:
    kind: str
    to: str
    subject: str
    body: str
    html: str | None = None


@dataclass(frozen=True)
class DeliveryReceipt:
    """What the sender confirmed. ``PROVIDER`` = a mail server accepted the message for delivery
    (not proof it reached the inbox). ``DEVELOPMENT`` = captured locally, not delivered."""

    mode: DeliveryMode
    provider: str
    message_id: str


class Notifier(ABC):
    mode: DeliveryMode

    @abstractmethod
    def send(self, message: OutboundMessage) -> DeliveryReceipt: ...


def _mime(message: OutboundMessage, sender: str, message_id: str) -> EmailMessage:
    email = EmailMessage()
    email["From"] = sender
    email["To"] = message.to
    email["Subject"] = message.subject
    email["Date"] = formatdate(localtime=False)
    email["Message-ID"] = message_id
    email.set_content(message.body)
    if message.html:
        email.add_alternative(message.html, subtype="html")
    return email


class MemoryNotifier(Notifier):
    """Keeps messages in memory (tests)."""

    mode: DeliveryMode = "DEVELOPMENT"

    def __init__(self) -> None:
        self.sent: list[OutboundMessage] = []

    def send(self, message: OutboundMessage) -> DeliveryReceipt:
        self.sent.append(message)
        logger.info("message_captured", extra={"kind": message.kind, "to": mask_email(message.to)})
        return DeliveryReceipt("DEVELOPMENT", "memory", f"<{uuid.uuid4().hex}@memory.invalid>")


class FileMailboxNotifier(Notifier):
    """Development mailbox: nothing leaves the machine. Each message is written to a git-ignored
    local folder twice: as JSON (for scripts/tests) and as an ``.eml`` file that any mail client
    (Outlook, Thunderbird, Windows Mail) opens to show the email as the candidate would see it."""

    mode: DeliveryMode = "DEVELOPMENT"
    SENDER = "VerifyAI (development mailbox) <no-reply@dev-mailbox.invalid>"

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def send(self, message: OutboundMessage) -> DeliveryReceipt:
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        stem = f"{stamp}-{message.kind}-{uuid.uuid4().hex[:8]}"
        message_id = make_msgid(domain="dev-mailbox.invalid")
        (self.directory / f"{stem}.json").write_text(
            json.dumps(
                {
                    **asdict(message),
                    "created_at": stamp,
                    "message_id": message_id,
                    "synthetic_dev_mailbox": True,
                    "delivered_to_recipient": False,
                }
            ),
            encoding="utf-8",
        )
        (self.directory / f"{stem}.eml").write_bytes(bytes(_mime(message, self.SENDER, message_id)))
        logger.info("message_captured", extra={"kind": message.kind, "to": mask_email(message.to)})
        return DeliveryReceipt("DEVELOPMENT", "dev-mailbox", message_id)


class NotificationDeliveryError(AppError):
    """The message could not be handed to the mail server. ``reason`` is a short technical code
    (the exception class) for internal records; it never contains secrets or the message."""

    status_code, code, title = 503, "notification_unavailable", "Email could not be sent"

    def __init__(self, detail: str, *, reason: str = "unknown") -> None:
        super().__init__(detail)
        self.reason = reason


class SmtpNotifier(Notifier):
    """Email via SMTP (STARTTLS or implicit TLS; plain only for local development, e.g. Mailpit).
    Works with any SMTP relay: Microsoft 365, SendGrid, Amazon SES, Mailgun, an internal relay."""

    mode: DeliveryMode = "PROVIDER"

    def __init__(
        self, host: str, port: int, security: str, sender: str, username: str | None,
        password: str | None, timeout: float,
    ) -> None:  # fmt: skip
        self.host, self.port, self.security = host, port, security
        self.sender, self.username, self.password, self.timeout = (
            sender,
            username,
            password,
            timeout,
        )

    def _domain(self) -> str:
        address = self.sender.rsplit("<", 1)[-1].rstrip(">").strip()
        return address.rsplit("@", 1)[-1] or "verifyai.invalid"

    def send(self, message: OutboundMessage) -> DeliveryReceipt:
        message_id = make_msgid(domain=self._domain())
        email = _mime(message, self.sender, message_id)
        try:
            smtp: smtplib.SMTP
            if self.security == "ssl":
                smtp = smtplib.SMTP_SSL(
                    self.host, self.port, timeout=self.timeout,
                    context=ssl.create_default_context(),
                )  # fmt: skip
            else:
                smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            with smtp:
                if self.security == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                if self.username and self.password:
                    smtp.login(self.username, self.password)
                refused = smtp.send_message(email)
            if refused:  # the server accepted the transaction but not this recipient
                raise smtplib.SMTPRecipientsRefused(refused)
        except (OSError, smtplib.SMTPException) as exc:
            # Never log the body (it holds a single-use link), the full address or credentials.
            reason = type(exc).__name__
            logger.error(
                "message_delivery_failed",
                extra={"kind": message.kind, "to": mask_email(message.to), "error": reason},
            )
            raise NotificationDeliveryError(
                "The email could not be sent right now. Nothing was changed; try again later.",
                reason=reason,
            ) from exc
        logger.info("message_sent", extra={"kind": message.kind, "to": mask_email(message.to)})
        return DeliveryReceipt("PROVIDER", "smtp", message_id)


def build_notifier(settings: Settings) -> Notifier:
    if settings.notifier == "smtp":
        if not settings.smtp_host or not settings.smtp_from:
            raise RuntimeError("VERIFYAI_SMTP_HOST and VERIFYAI_SMTP_FROM are required for smtp")
        return SmtpNotifier(
            settings.smtp_host, settings.smtp_port, settings.smtp_security, settings.smtp_from,
            settings.smtp_username,
            settings.smtp_password.get_secret_value() if settings.smtp_password else None,
            settings.smtp_timeout_seconds,
        )  # fmt: skip
    if settings.environment == "production":  # also enforced by Settings
        raise RuntimeError("Development notifiers cannot be used in production.")
    if settings.notifier == "memory":
        return MemoryNotifier()
    return FileMailboxNotifier(Path(settings.dev_mailbox_dir))
