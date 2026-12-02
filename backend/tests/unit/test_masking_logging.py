from __future__ import annotations

import io
import json
import logging

import pytest

from verifyai.core.logging import JsonFormatter, MaskingFilter
from verifyai.core.masking import REDACTED, mask_email, mask_identifier, mask_text, sanitize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("100123456789", "XXXXXXXX6789"), ("1001 2345 6789", "XXXXXXXX6789"), ("12", "XX")],
)
def test_mask_identifier(raw: str, expected: str) -> None:
    assert mask_identifier(raw) == expected


def test_mask_text_masks_uan_aadhaar_pan_and_email() -> None:
    text = (
        "UAN 100123456789, Aadhaar 1234-5678-9012, PAN ABCDE1234F, mail jane.doe@corp.example.com"
    )
    masked = mask_text(text)
    for secret in ("100123456789", "1234-5678-9012", "ABCDE1234F", "jane.doe@"):
        assert secret not in masked
    assert "XXXXXXXX6789" in masked and "XXXXXXXX9012" in masked
    assert "XXXXX1234X" in masked and "j***@corp.example.com" in masked


def test_mask_text_leaves_ordinary_numbers() -> None:
    assert mask_text("2022 to 2024, 3 years, ID EMP1234") == "2022 to 2024, 3 years, ID EMP1234"


def test_mask_email() -> None:
    assert mask_email("a@b.example.com") == "a***@b.example.com"


def test_sanitize_redacts_sensitive_keys_recursively() -> None:
    data = {
        "password": "p",
        "nested": {"session_token": "t", "uan_number": "100123456789", "ok": "fine"},
        "list": [{"otp": "1234"}, "100123456789"],
    }
    out = sanitize(data)
    assert out["password"] == REDACTED
    assert out["nested"] == {"session_token": REDACTED, "uan_number": REDACTED, "ok": "fine"}
    assert out["list"] == [{"otp": REDACTED}, "XXXXXXXX6789"]


def test_logging_filter_masks_message_args_and_extras() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(MaskingFilter())
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("test.masking")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.warning(
        "uan %s for %s", "100123456789", "x.y@corp.example.com", extra={"password": "s3cret"}
    )
    record = json.loads(stream.getvalue())
    assert "100123456789" not in stream.getvalue() and "s3cret" not in stream.getvalue()
    assert record["msg"] == "uan XXXXXXXX6789 for x***@corp.example.com"
    assert record["password"] == REDACTED


@pytest.mark.parametrize(
    "raw",
    [
        "refresh 1000.rt.0123456789abcdef0123456789abcdef failed",
        "token=1000.8cb99d0000000000000009be93.9b8f000000000000000f",
        "Authorization: Zoho-oauthtoken 1000.at.ffff",
        "header Bearer eyJhbGciOiJIUzI1NiJ9.abc",
        "secret zwh_AbCdEfGhIjKlMnOpQrStUvWxYz012345",
    ],
)
def test_integration_secrets_are_redacted(raw: str) -> None:
    masked = mask_text(raw)
    assert "[REDACTED]" in masked
    for secret in ("0123456789abcdef", "8cb99d", "1000.at.ffff", "eyJhbGci", "AbCdEfGh"):
        assert secret not in masked


def test_ordinary_numbers_are_not_redacted() -> None:
    assert mask_text("amount 1000.50, version 1000.2") == "amount 1000.50, version 1000.2"
