"""Filters for what comes in and what goes out, and safe failures.

Access is never decided here: these filters are a second line of defence.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute
from sqlalchemy.exc import SQLAlchemyError

from verifyai.core.errors import AppError
from verifyai.core.masking import REDACTED, mask_text

logger = logging.getLogger("verifyai.chat")


class ChatUnavailableError(AppError):
    status_code, code, title = 503, "chat_unavailable", "The assistant is not available right now"


class SafeRoute(APIRoute):
    """A database error becomes a plain 503. Its text, which can quote chat messages or case data,
    is neither returned nor logged."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def safe(request: Request) -> Response:
            try:
                return await handler(request)
            except SQLAlchemyError as exc:
                logger.error("chat_database_error", extra={"error": type(exc).__name__})
                raise ChatUnavailableError(
                    "The assistant is not available right now. You can still use the case pages."
                ) from None

        return safe


# --- what people type -----------------------------------------------------------------------------

# Letters of other alphabets that look like Latin ones (Cyrillic and Greek).
_LOOKALIKES = str.maketrans("аеорсухіјѕһԁԛԝαεορτυνικ", "aeopcyxijshdqwaeoptuvik")


def normalise(text: str) -> str:
    """One spelling for the rules: full-width letters, accents and look-alike letters cannot be
    used to slip past them. Only for matching; the text that is stored stays as it was typed."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.translate(_LOOKALIKES).replace(chr(0x2019), "'")
    return " ".join(text.split())


# People should never type these, but some will.
_SECRET = re.compile(
    r"(?i)\b(pass ?word|pass ?code|pwd|otp|one[- ]time (?:password|code)|cvv|pin(?: code| number)?|"
    r"api[ _-]?key|access token|secret(?: key)?)\b(\s*(?:is|was|=|:|-)\s*)(\S+)"
)
_PASSPORT = re.compile(r"(?i)(\bpassport\b[^A-Z0-9]{0,20}(?:(?:no|number|is)\b[^A-Z0-9]{0,5}){0,3})"
                       r"[A-Z]\d{7}\b")  # fmt: skip
_IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
# Bank account and card numbers: 11 to 19 digits, also in groups.
_LONG_NUMBER = re.compile(
    r"(?<![\w-])(?:\d{11,19}|\d{4}(?:[ -]\d{4}){2,3}(?:[ -]\d{1,3})?)(?![\w-])"
)


def redact(text: str) -> str:
    """For storage and for a model: personal numbers and secrets are removed."""
    text = _SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    text = _PASSPORT.sub(lambda m: f"{m.group(1)}{REDACTED}", text)
    # Before the general masking, which would leave part of a grouped number.
    text = _IFSC.sub(REDACTED, _LONG_NUMBER.sub(REDACTED, text))
    return mask_text(text)


# --- what a model writes --------------------------------------------------------------------------

_MARKUP = re.compile(
    r"https?:|www\.|javascript:|data:|mailto:|<[^>]*>|[<>]|\]\(|!\[|```|&#|&[a-z]+;", re.IGNORECASE
)


def has_markup(text: str) -> bool:
    """Links, HTML, Markdown links or control characters: never part of an explanation."""
    return bool(_MARKUP.search(text)) or any(not ch.isprintable() for ch in text)
