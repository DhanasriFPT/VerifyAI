"""Opaque cursor helpers for keyset pagination."""

from __future__ import annotations

import base64
import json
from typing import Any

from verifyai.core.errors import AppError


class InvalidCursorError(AppError):
    status_code, code, title = 400, "invalid_cursor", "Invalid pagination cursor"


def encode_cursor(values: list[Any]) -> str:
    raw = json.dumps(values, default=str, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> list[Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, json.JSONDecodeError) as exc:
        raise InvalidCursorError() from exc
    if not isinstance(values, list):
        raise InvalidCursorError()
    return values
