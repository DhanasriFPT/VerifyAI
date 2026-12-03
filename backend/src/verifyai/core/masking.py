"""Masking of sensitive values for logs, audit details and API display.

Never log full UAN, government identifiers, passwords, OTPs, tokens or document contents.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

# Keys whose values must never be stored in logs or audit details.
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "otp",
    "pin",
    "credential",
    "authorization",
    "cookie",
    "uan",
    "aadhaar",
    "aadhar",
    "pan_number",
    "passport_number",
    "phone",
    "document_text",
    "ocr_text",
)

# 12-digit identifiers (UAN, Aadhaar), optionally grouped 4-4-4.
_TWELVE_DIGIT_ID = re.compile(r"(?<!\d)(\d{4})[ -]?(\d{4})[ -]?(\d{4})(?!\d)")
# Indian PAN format.
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
# Phone numbers: optional +country code, 10 national digits (spaces/dashes allowed).
_PHONE = re.compile(r"(?<![\w])(\+\d{1,3}[ -]?)?(\d[ -]?){6}(\d{4})(?![\w])")
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

# VerifyAI's own references: record ids (UUID) and SHA-256 digests. Their digits are random, so
# parts of them can look like a phone or identity number. They are never masked.
_OWN_REFERENCE = re.compile(
    r"(?<![\w-])(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{64})"
    r"(?![\w-])"
)

# Integration secrets (defence in depth: they are never passed to a logger on purpose).
# Zoho OAuth access/refresh tokens look like "1000.<hex>.<hex>".
_ZOHO_TOKEN = re.compile(r"\b1000\.[A-Za-z0-9]{2,}\.[A-Za-z0-9.]{8,}")
_AUTH_VALUE = re.compile(r"(?i)\b(Zoho-oauthtoken|Bearer)\s+[^\s,;\"']+")
_WEBHOOK_SECRET = re.compile(r"\bzwh_[A-Za-z0-9_-]{16,}")


def mask_identifier(value: str, visible: int = 4) -> str:
    """Mask all but the last ``visible`` characters, e.g. a UAN -> ``XXXXXXXX1234``."""
    compact = re.sub(r"[\s-]", "", value)
    if len(compact) <= visible:
        return "X" * len(compact)
    return "X" * (len(compact) - visible) + compact[-visible:]


def mask_email(value: str) -> str:
    return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", value)


def mask_identifiers(text: str) -> str:
    """Mask government/EPF identifiers only (12-digit UAN/Aadhaar, PAN), keeping other text.

    Used for document text sent to AI providers and returned by the API: dates, names and
    employee IDs stay readable, identifiers keep only their last four characters.
    """
    text = _TWELVE_DIGIT_ID.sub(lambda m: "XXXXXXXX" + m.group(3), text)
    return _PAN.sub(lambda m: "XXXXX" + m.group(0)[5:9] + "X", text)


def mask_secrets(text: str) -> str:
    """Redact Zoho OAuth tokens, Authorization header values and webhook secrets."""
    text = _AUTH_VALUE.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
    text = _ZOHO_TOKEN.sub(REDACTED, text)
    return _WEBHOOK_SECRET.sub(REDACTED, text)


def mask_text(text: str) -> str:
    """Mask identifier-like substrings and secrets in free text (record ids stay readable)."""
    text = mask_secrets(text)
    out, end = [], 0
    for m in _OWN_REFERENCE.finditer(text):
        out += [_mask_personal(text[end : m.start()]), m.group(0)]
        end = m.end()
    return "".join([*out, _mask_personal(text[end:])])


def _mask_personal(text: str) -> str:
    text = _TWELVE_DIGIT_ID.sub(lambda m: "XXXXXXXX" + m.group(3), text)
    text = _PAN.sub(lambda m: "XXXXX" + m.group(0)[5:9] + "X", text)
    text = _PHONE.sub(lambda m: "XXXXXX" + m.group(3), text)
    return mask_email(text)


def _is_sensitive_key(key: str) -> bool:
    k = key.lower()
    return any(part in k for part in _SENSITIVE_KEY_PARTS)


def sanitize(value: Any) -> Any:
    """Recursively redact sensitive keys and mask identifier-like strings."""
    if isinstance(value, Mapping):
        return {
            str(k): (REDACTED if _is_sensitive_key(str(k)) else sanitize(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return mask_text(value)
    return value
