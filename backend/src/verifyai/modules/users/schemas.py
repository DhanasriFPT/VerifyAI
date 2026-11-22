from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from verifyai.core.security import MIN_PASSWORD_LENGTH
from verifyai.modules.identity.permissions import STAFF_ROLES, RoleCode


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    status: str
    roles: list[str]
    last_login_at: datetime | None
    created_at: datetime
    # While the account is INVITED: expiry of its latest open invitation link (may be in the
    # past, so the UI can show "expired"). None for other accounts.
    invitation_expires_at: datetime | None = None


class UserPage(BaseModel):
    items: list[UserOut]
    next_cursor: str | None


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)
    roles: list[RoleCode] = Field(min_length=1)

    @field_validator("roles")
    @classmethod
    def _staff_roles_only(cls, roles: list[RoleCode]) -> list[RoleCode]:
        # Candidates are onboarded through case invitations (later milestone), not here.
        if any(r not in STAFF_ROLES for r in roles):
            raise ValueError("Only staff roles can be assigned here")
        return sorted(set(roles))

    @field_validator("full_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Full name is required")
        return v


# Roles an administrator can invite. ADMIN is not invitable: the first administrator comes from
# organization registration. CANDIDATE uses case invitations instead.
INVITABLE_ROLES = frozenset({RoleCode.HR_RECRUITER, RoleCode.BGV_ANALYST, RoleCode.AUDITOR})


class UserInvite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: RoleCode = RoleCode.HR_RECRUITER

    @field_validator("role")
    @classmethod
    def _invitable(cls, role: RoleCode) -> RoleCode:
        if role not in INVITABLE_ROLES:
            raise ValueError("This role cannot be assigned by invitation")
        return role

    @field_validator("full_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Full name is required")
        return v


class InvitationOut(BaseModel):
    user: UserOut
    expires_at: datetime
    # DEVELOPMENT = captured in the local dev mailbox, not delivered to the invitee.
    delivery_mode: Literal["DEVELOPMENT", "PROVIDER"]
