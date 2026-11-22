from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from verifyai.core.security import MIN_PASSWORD_LENGTH


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class MeUser(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str


class MeOrganization(BaseModel):
    id: uuid.UUID
    name: str


class MeResponse(BaseModel):
    user: MeUser
    organization: MeOrganization
    roles: list[str]
    permissions: list[str]


# --- organization registration, password reset and staff invitation acceptance -----------------

_DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def normalize_domain(value: str) -> str:
    """'https://www.Example.com/about' -> 'example.com'. Raises ValueError when not a domain."""
    v = value.strip().lower()
    v = re.sub(r"^[a-z]+://", "", v).split("/", 1)[0].split(":", 1)[0].rstrip(".")
    v = v.removeprefix("www.")
    if not _DOMAIN_RE.match(v):
        raise ValueError("Enter your company's domain, for example example.com")
    return v


def email_matches_domain(email: str, domain: str) -> bool:
    host = email.rsplit("@", 1)[-1].lower()
    return host == domain or host.endswith(f".{domain}")


class _Password(BaseModel):
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)


class RegisterOrganizationRequest(_Password):
    # Unknown fields (e.g. "role") are rejected: the registering user always becomes ADMIN.
    model_config = ConfigDict(extra="forbid")

    organization_name: str = Field(min_length=2, max_length=200)
    company_domain: str = Field(min_length=4, max_length=253)
    admin_name: str = Field(min_length=1, max_length=200)
    work_email: EmailStr

    @field_validator("organization_name", "admin_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("This field is required")
        return v

    @field_validator("company_domain")
    @classmethod
    def _domain(cls, v: str) -> str:
        return normalize_domain(v)

    @model_validator(mode="after")
    def _email_in_domain(self) -> RegisterOrganizationRequest:
        if not email_matches_domain(str(self.work_email), self.company_domain):
            raise ValueError("Use your work email address on the company domain")
        if self.password.strip().lower() == str(self.work_email).lower():
            raise ValueError("Choose a password that is different from your email address")
        return self


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class TokenPasswordRequest(_Password):
    """Reset a password or activate an invited account (token from the emailed link)."""

    token: str = Field(min_length=20, max_length=128)


class AccountMessage(BaseModel):
    message: str
