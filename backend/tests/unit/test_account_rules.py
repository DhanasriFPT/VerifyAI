"""Registration input rules and staff account emails."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from verifyai.modules.identity.account_email import (
    password_reset_message,
    staff_invitation_message,
)
from verifyai.modules.identity.schemas import (
    RegisterOrganizationRequest,
    email_matches_domain,
    normalize_domain,
)
from verifyai.modules.users.schemas import UserInvite

EXPIRES = datetime(2026, 12, 1, 10, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("example.com", "example.com"),
        ("  Example.COM ", "example.com"),
        ("https://www.example.com/careers", "example.com"),
        ("http://hr.example.co.uk:8080", "hr.example.co.uk"),
        ("example.com.", "example.com"),
    ],
)
def test_normalize_domain(raw: str, expected: str) -> None:
    assert normalize_domain(raw) == expected


@pytest.mark.parametrize("raw", ["", "localhost", "exa mple.com", "-bad-.com", "a@b.com", "x.c"])
def test_normalize_domain_rejects_non_domains(raw: str) -> None:
    with pytest.raises(ValueError, match="domain"):
        normalize_domain(raw)


def test_email_must_be_on_domain_or_subdomain() -> None:
    assert email_matches_domain("a@example.com", "example.com")
    assert email_matches_domain("a@hr.example.com", "example.com")
    assert not email_matches_domain("a@notexample.com", "example.com")
    assert not email_matches_domain("a@example.com.evil.test", "example.com")


def _body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "organization_name": "Synthetic Org",
        "company_domain": "example.com",
        "admin_name": "Synthetic Admin",
        "work_email": "admin@example.com",
        "password": "Synthetic-Pass-123",
    }
    body.update(overrides)
    return body


def test_registration_forbids_role_fields_and_password_equal_to_email() -> None:
    RegisterOrganizationRequest.model_validate(_body())
    with pytest.raises(ValidationError):
        RegisterOrganizationRequest.model_validate(_body(role="ADMIN"))
    with pytest.raises(ValidationError):
        RegisterOrganizationRequest.model_validate(
            _body(work_email="admin.long.name@example.com", password="admin.long.name@example.com")
        )


def test_invite_defaults_to_hr_and_rejects_admin() -> None:
    assert UserInvite.model_validate({"email": "a@b.example.com", "full_name": "A"}).role == (
        "HR_RECRUITER"
    )
    with pytest.raises(ValidationError):
        UserInvite.model_validate({"email": "a@b.example.com", "full_name": "A", "role": "ADMIN"})


def test_account_emails_contain_link_and_expiry_and_escape_html() -> None:
    link = "https://app.example.com/activate-account#token=abc"
    m = staff_invitation_message(
        to="hr@example.com",
        full_name="<b>Synthetic</b>",
        organization_name="Org & Co",
        role_label="HR / Recruiter",
        link=link,
        expires_at=EXPIRES,
    )
    assert m.kind == "staff_invitation" and link in m.body and "01 December 2026" in m.body
    assert m.html and "&lt;b&gt;Synthetic&lt;/b&gt;" in m.html and "Org &amp; Co" in m.html
    r = password_reset_message(
        to="hr@example.com", full_name="Synthetic", link=link, expires_at=EXPIRES
    )
    assert r.kind == "password_reset" and link in r.body and "ignore this email" in r.body
