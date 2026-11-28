"""Malware scanning abstraction.

Every upload is scanned before it is stored; infected files are rejected and never stored. If the
scanner is unavailable the upload fails closed.

* ``DevSignatureScanner`` - development/tests only (detects the industry-standard EICAR file).
* ``ClamdScanner`` - streams the file to a ClamAV daemon (``clamd``) with the INSTREAM command.
  Anything other than a clear "OK" or "FOUND" answer (timeouts, size-limit errors, protocol
  errors) is treated as unavailable, so the upload is refused.

Production settings only allow ``clamd`` (see ``Settings._production_guards``).
"""

from __future__ import annotations

import socket
import struct
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum

from verifyai.core.config import Settings


class ScanVerdict(StrEnum):
    CLEAN = "CLEAN"
    INFECTED = "INFECTED"


@dataclass(frozen=True)
class ScanResult:
    verdict: ScanVerdict
    engine: str
    signature: str | None = None


class ScannerUnavailableError(Exception):
    """The scanner could not give a verdict; the upload must be refused (fail closed)."""


class MalwareScanner(ABC):
    engine: str

    @abstractmethod
    def scan(self, data: bytes) -> ScanResult: ...


# The EICAR anti-malware test string (harmless by design; recognised by every scanner). Built
# from parts so this source file itself is not flagged by host anti-virus software.
EICAR_SIGNATURE = b"".join(
    (rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$", b"EICAR-STANDARD-", b"ANTIVIRUS-TEST-FILE!$H+H*")
)


class DevSignatureScanner(MalwareScanner):
    """Development/test scanner: flags the EICAR test signature only. Not real protection."""

    engine = "dev-signature-scanner/1"

    def scan(self, data: bytes) -> ScanResult:
        if EICAR_SIGNATURE in data:
            return ScanResult(ScanVerdict.INFECTED, self.engine, "EICAR-Test-File")
        return ScanResult(ScanVerdict.CLEAN, self.engine)


class ClamdScanner(MalwareScanner):
    """ClamAV daemon over TCP (``INSTREAM``). Fails closed on any unclear answer."""

    CHUNK = 64 * 1024

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self.engine = "clamd"
        self._described: str | None = None

    def describe(self) -> str:
        """Engine and signature-database version, e.g. "ClamAV 1.4.1 sigs 27470 (Tue Nov 18
        2026)". Recorded with every scan; falls back to "clamd" if the version is unavailable."""
        if self._described is None:
            try:
                with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
                    s.sendall(b"zVERSION\0")
                    reply = b""
                    while not reply.endswith(b"\0"):
                        part = s.recv(4096)
                        if not part:
                            break
                        reply += part
                text = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
                engine, _, rest = text.partition("/")
                db_version, _, db_date = rest.partition("/")
                label = engine or "clamd"
                if db_version:
                    label += f" sigs {db_version}"
                if db_date:
                    label += f" ({db_date})"
                self._described = label[:64]
            except OSError:
                return "clamd"
        return self._described

    def scan(self, data: bytes) -> ScanResult:
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.sendall(b"zINSTREAM\0")
                for i in range(0, len(data), self.CHUNK):
                    chunk = data[i : i + self.CHUNK]
                    sock.sendall(struct.pack("!L", len(chunk)) + chunk)
                sock.sendall(struct.pack("!L", 0))
                reply = b""
                while not reply.endswith(b"\0"):
                    part = sock.recv(4096)
                    if not part:
                        break
                    reply += part
        except OSError as exc:
            raise ScannerUnavailableError("clamd could not be reached") from exc
        answer = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
        # "stream: OK" | "stream: <signature> FOUND" | "<reason> ERROR"
        if answer == "stream: OK":
            return ScanResult(ScanVerdict.CLEAN, self.describe())
        if answer.startswith("stream: ") and answer.endswith(" FOUND"):
            signature = answer[len("stream: ") : -len(" FOUND")].strip()[:120]
            return ScanResult(ScanVerdict.INFECTED, self.describe(), signature or "unknown")
        raise ScannerUnavailableError("clamd did not return a clear verdict")


def build_scanner(settings: Settings) -> MalwareScanner:
    if settings.malware_scanner == "clamd":
        return ClamdScanner(
            settings.clamd_host, settings.clamd_port, settings.clamd_timeout_seconds
        )
    if settings.environment == "production":  # also enforced by Settings
        raise RuntimeError("The development scanner cannot be used in production.")
    return DevSignatureScanner()
