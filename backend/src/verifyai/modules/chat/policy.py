"""Who may use the chat, and about which case.

The browser never decides: the actor comes from the session, a candidate's case comes from the
candidate session, and case access is checked again for every request. The administrator
role on its own gives basic facts only (list, status, missing documents, outcome, next step): no
document contents, differences, reports or audit trail.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from verifyai.modules.audit.service import ActorType
from verifyai.modules.candidate_portal.auth import CandidatePrincipal
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.identity.permissions import Permission, RoleCode, permissions_for
from verifyai.modules.identity.service import Principal


class Audience(StrEnum):
    """Which answers and suggestions apply. Never used to decide access."""

    CANDIDATE = "CANDIDATE"
    ANALYST = "ANALYST"
    HR = "HR"
    AUDITOR = "AUDITOR"
    ADMIN = "ADMIN"


# Reach every case of the organisation, and nothing that opens evidence or reports.
ADMIN_BASIC = frozenset({Permission.CASES_READ, Permission.CASES_MANAGE})


@dataclass(frozen=True)
class ChatActor:
    organization_id: uuid.UUID
    audience: Audience
    roles: frozenset[str]
    # From every role except administrator; ADMIN_BASIC for a person who is only administrator.
    case_permissions: frozenset[Permission]
    user_id: uuid.UUID | None = None
    candidate_id: uuid.UUID | None = None
    candidate_case_id: uuid.UUID | None = None

    @property
    def is_candidate(self) -> bool:
        return self.candidate_id is not None

    @property
    def id(self) -> uuid.UUID:
        owner = self.user_id or self.candidate_id
        assert owner is not None
        return owner

    @property
    def actor_type(self) -> ActorType:
        return ActorType.CANDIDATE if self.is_candidate else ActorType.USER


def staff_actor(p: Principal) -> ChatActor:
    perms = permissions_for(p.roles - {RoleCode.ADMIN.value})
    if Permission.REVIEWS_MANAGE in perms:
        audience = Audience.ANALYST
    elif Permission.CASES_MANAGE in perms:
        audience = Audience.HR
    elif Permission.AUDIT_READ in perms:
        audience = Audience.AUDITOR
    else:
        audience = Audience.ADMIN
        if RoleCode.ADMIN.value in p.roles:
            perms = ADMIN_BASIC
    return ChatActor(
        organization_id=p.organization_id, audience=audience, roles=p.roles,
        case_permissions=perms, user_id=p.user_id,
    )  # fmt: skip


def candidate_actor(p: CandidatePrincipal) -> ChatActor:
    return ChatActor(
        organization_id=p.organization_id, audience=Audience.CANDIDATE,
        roles=frozenset({RoleCode.CANDIDATE.value}), case_permissions=frozenset(),
        candidate_id=p.candidate_id, candidate_case_id=p.case_id,
    )  # fmt: skip


def may_access(actor: ChatActor, case: BgvCase) -> bool:
    if case.organization_id != actor.organization_id:
        return False
    if actor.is_candidate:
        return case.id == actor.candidate_case_id and case.candidate_id == actor.candidate_id
    perms = actor.case_permissions
    if Permission.CASES_READ not in perms:
        return False
    # HR, auditors, administrators: every case of the organisation. Analysts: assigned cases.
    if Permission.CASES_MANAGE in perms or Permission.AUDIT_READ in perms:
        return True
    return case.assigned_analyst_id == actor.user_id


def case_filter(actor: ChatActor) -> list[Any]:
    """The same rule as ``may_access``, as query conditions."""
    conditions: list[Any] = [BgvCase.organization_id == actor.organization_id]
    if actor.is_candidate:
        return [
            *conditions,
            BgvCase.id == actor.candidate_case_id,
            BgvCase.candidate_id == actor.candidate_id,
        ]
    perms = actor.case_permissions
    if Permission.CASES_READ not in perms:
        return [false()]
    if Permission.CASES_MANAGE not in perms and Permission.AUDIT_READ not in perms:
        conditions.append(BgvCase.assigned_analyst_id == actor.user_id)
    return conditions


def find_case(db: Session, actor: ChatActor, case_id: uuid.UUID) -> BgvCase | None:
    """The case, only if this actor may ask about it. Callers cannot tell "does not exist" from
    "not permitted"."""
    case = db.execute(select(BgvCase).where(BgvCase.id == case_id)).scalar_one_or_none()
    return case if case is not None and may_access(actor, case) else None
