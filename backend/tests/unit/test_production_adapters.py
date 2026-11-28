"""ClamAV (clamd) scanner and SMTP notifier adapters, tested against in-process protocol fakes,
plus the production configuration guards."""

from __future__ import annotations

import logging
import socket
import socketserver
import struct
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from pydantic import ValidationError

from verifyai.core.config import Settings
from verifyai.core.notifications import (
    FileMailboxNotifier,
    NotificationDeliveryError,
    OutboundMessage,
    SmtpNotifier,
    build_notifier,
)
from verifyai.modules.documents.scanning import (
    EICAR_SIGNATURE,
    ClamdScanner,
    DevSignatureScanner,
    ScannerUnavailableError,
    ScanVerdict,
    build_scanner,
)


@contextmanager
def serve(handler: type[socketserver.BaseRequestHandler]) -> Iterator[int]:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# --- clamd ------------------------------------------------------------------------------------

RECEIVED: list[bytes] = []


class FakeClamd(socketserver.BaseRequestHandler):
    """Implements clamd's INSTREAM: z-command, length-prefixed chunks, zero-length terminator."""

    limit = 10_000_000
    mode = "normal"

    def handle(self) -> None:
        f = self.request.makefile("rb")
        command = b""
        while not command.endswith(b"\0"):
            command += f.read(1)
        if command == b"zVERSION\0":
            self.request.sendall(b"ClamAV 1.4.1/27470/Tue Nov 18 09:00:00 2026\0")
            return
        assert command == b"zINSTREAM\0"
        data = b""
        while True:
            (size,) = struct.unpack("!L", f.read(4))
            if size == 0:
                break
            data += f.read(size)
        RECEIVED.append(data)
        if self.mode == "silent":
            return
        if self.mode == "garbage":
            self.request.sendall(b"something unexpected\0")
        elif len(data) > self.limit:
            self.request.sendall(b"INSTREAM size limit exceeded. ERROR\0")
        elif EICAR_SIGNATURE in data:
            self.request.sendall(b"stream: Eicar-Test-Signature FOUND\0")
        else:
            self.request.sendall(b"stream: OK\0")


def test_clamd_clean_and_infected() -> None:
    with serve(FakeClamd) as port:
        scanner = ClamdScanner("127.0.0.1", port, timeout=5)
        clean = scanner.scan(b"%PDF-1.4 synthetic")
        assert (clean.verdict, clean.signature) == (ScanVerdict.CLEAN, None)
        # Engine and signature-database versions are recorded with every scan.
        assert clean.engine == "ClamAV 1.4.1 sigs 27470 (Tue Nov 18 09:00:00 2026)"
        bad = scanner.scan(b"%PDF " + EICAR_SIGNATURE)
        assert (bad.verdict, bad.signature) == (ScanVerdict.INFECTED, "Eicar-Test-Signature")


def test_clamd_streams_large_files_in_chunks() -> None:
    RECEIVED.clear()
    payload = bytes(range(256)) * 1000  # 256 kB -> several 64 kB chunks
    with serve(FakeClamd) as port:
        assert ClamdScanner("127.0.0.1", port, timeout=5).scan(payload).verdict == ScanVerdict.CLEAN
    assert RECEIVED[-1] == payload


@pytest.mark.parametrize("mode", ["limit", "garbage", "silent"])
def test_clamd_unclear_answers_fail_closed(mode: str) -> None:
    handler = type("H", (FakeClamd,), {"mode": mode, "limit": 10 if mode == "limit" else 10**9})
    with serve(handler) as port, pytest.raises(ScannerUnavailableError):
        ClamdScanner("127.0.0.1", port, timeout=5).scan(b"x" * 100)


def test_clamd_unreachable_fails_closed() -> None:
    with pytest.raises(ScannerUnavailableError):
        ClamdScanner("127.0.0.1", free_port(), timeout=2).scan(b"data")


# --- SMTP ------------------------------------------------------------------------------------

MAILBOX: list[dict[str, Any]] = []


class FakeSmtp(socketserver.StreamRequestHandler):
    """Minimal ESMTP server (no TLS) - enough for smtplib's send_message."""

    reject_rcpt = False

    def reply(self, line: str) -> None:
        self.wfile.write((line + "\r\n").encode())

    def handle(self) -> None:
        self.reply("220 fake ESMTP")
        mail: dict[str, Any] = {"rcpt": []}
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            cmd = raw.decode().strip()
            verb = cmd.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                self.reply("250 fake")
            elif verb == "MAIL":
                mail["from"] = cmd
                self.reply("250 OK")
            elif verb == "RCPT":
                if self.reject_rcpt:
                    self.reply("550 mailbox unavailable")
                else:
                    mail["rcpt"].append(cmd)
                    self.reply("250 OK")
            elif verb == "DATA":
                self.reply("354 end with .")
                body = []
                while (line := self.rfile.readline()) not in (b".\r\n", b""):
                    body.append(line)
                mail["data"] = b"".join(body).decode()
                MAILBOX.append(mail)
                self.reply("250 queued")
            elif verb == "QUIT":
                self.reply("221 bye")
                return
            else:
                self.reply("502 not implemented")


MESSAGE = OutboundMessage(
    kind="case_invitation", to="candidate.a@synthetic-candidate.example.com",
    subject="Demo invitation", body="Open your secure link: https://app.example/candidate/tok123",
)  # fmt: skip


def notifier(port: int) -> SmtpNotifier:
    return SmtpNotifier("127.0.0.1", port, "none", "noreply@verifyai.example.com", None, None, 5)


def test_smtp_delivers_message(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    MAILBOX.clear()
    with serve(FakeSmtp) as port:
        notifier(port).send(MESSAGE)
    [mail] = MAILBOX
    assert "candidate.a@synthetic-candidate.example.com" in mail["rcpt"][0]
    assert "Subject: Demo invitation" in mail["data"] and "tok123" in mail["data"]
    logs = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert "tok123" not in logs and "candidate.a@synthetic" not in logs  # masked, no body


def test_smtp_failure_raises_and_never_logs_the_link(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    handler = type("H", (FakeSmtp,), {"reject_rcpt": True})
    with serve(handler) as port, pytest.raises(NotificationDeliveryError):
        notifier(port).send(MESSAGE)
    with pytest.raises(NotificationDeliveryError):
        notifier(free_port()).send(MESSAGE)
    assert "tok123" not in " ".join(str(r.__dict__) for r in caplog.records)


# --- configuration -------------------------------------------------------------------------------

BASE: dict[str, Any] = {"database_url": "postgresql+psycopg://u:p@localhost/db"}
PROD: dict[str, Any] = {
    **BASE, "environment": "production", "cookie_secure": True, "malware_scanner": "clamd",
    "notifier": "smtp", "smtp_host": "smtp.example.com", "smtp_from": "noreply@example.com",
}  # fmt: skip


def test_valid_production_settings_select_the_real_adapters() -> None:
    s = Settings(**PROD)
    assert isinstance(build_scanner(s), ClamdScanner)
    assert isinstance(build_notifier(s), SmtpNotifier)


@pytest.mark.parametrize(
    ("override", "message"),
    [({"malware_scanner": "dev"}, "MALWARE_SCANNER"), ({"notifier": "file"}, "NOTIFIER"),
     ({"notifier": "memory"}, "NOTIFIER"), ({"smtp_host": None}, "SMTP_HOST"),
     ({"smtp_from": None}, "SMTP_HOST"), ({"smtp_security": "none"}, "SMTP_SECURITY"),
     ({"cookie_secure": False}, "COOKIE_SECURE")],
)  # fmt: skip
def test_production_refuses_development_components(override: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings(**{**PROD, **override})


def test_development_defaults_are_unchanged(tmp_path: Any) -> None:
    s = Settings(**BASE, dev_mailbox_dir=str(tmp_path))
    assert isinstance(build_scanner(s), DevSignatureScanner)
    assert isinstance(build_notifier(s), FileMailboxNotifier)
