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


@pytest.mark.parametrize(
    "reference",
    [
        "89624033-7525-4a2a-b249-ca0b6373d400",  # parts look like identity numbers
        "be1f2774-6519-4124-bd17-24f0b2754538",
        "d7b738a4-d67a-4869-9209-0292ca7de373",
        "12345678-1234-1234-1234-123456789012",
        "a123456789012b" + "c" * 50,
    ],
)
def test_record_ids_and_digests_are_not_masked(reference: str) -> None:
    assert mask_text(reference) == reference
    path = f"/api/v1/cases/{reference}/agents"
    assert mask_text(path) == path
    assert sanitize({"run_id": reference}) == {"run_id": reference}


@pytest.mark.parametrize(
    "text",
    [
        "123412341234",
        "1234-1234-1234",
        "1234 1234 1234",
        "+91 98765 43210",
        "9876543210",
        "ABCDE1234F",
        "someone@example.com",
        "x-12345678-1234-1234-1234-123456789012",  # not exactly a record id
    ],
)
def test_personal_numbers_next_to_a_record_id_are_still_masked(text: str) -> None:
    rid = "89624033-7525-4a2a-b249-ca0b6373d400"
    masked = mask_text(f"case {rid} note {text} end {rid}")
    assert masked.count(rid) == 2 and text not in masked
