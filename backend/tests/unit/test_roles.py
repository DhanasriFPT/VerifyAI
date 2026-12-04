"""Role -> permission matrix. Changing who can see what must be a deliberate, reviewed change."""

from __future__ import annotations

import pytest

from verifyai.modules.identity.permissions import Permission as P  # noqa: N817
from verifyai.modules.identity.permissions import permissions_for

EXPECTED: dict[str, set[P]] = {
    "ADMIN": set(P),
    "HR_RECRUITER": {
        P.STAFF_PORTAL, P.DASHBOARD_VIEW, P.CANDIDATES_READ, P.CANDIDATES_MANAGE, P.CASES_READ,
        P.CASES_MANAGE, P.REPORTS_READ, P.CANDIDATES_IMPORT, P.INTEGRATIONS_SYNC,
        P.CHAT_ACCESS,
    },
    "BGV_ANALYST": {
        P.STAFF_PORTAL, P.DASHBOARD_VIEW, P.QUEUES_VIEW, P.CANDIDATES_READ, P.CASES_READ,
        P.DOCUMENTS_READ, P.REVIEWS_READ, P.REVIEWS_MANAGE, P.DISCREPANCIES_READ, P.ASSISTANT_USE,
        P.REPORTS_READ, P.TEMPLATES_READ, P.TEMPLATES_MANAGE, P.CHAT_ACCESS,
    },
    "AUDITOR": {
        P.STAFF_PORTAL, P.DASHBOARD_VIEW, P.CASES_READ, P.DOCUMENTS_READ, P.DISCREPANCIES_READ,
        P.REPORTS_READ, P.AUDIT_READ, P.TEMPLATES_READ, P.INTEGRATIONS_READ, P.CHAT_ACCESS,
    },
    "CANDIDATE": set(),
}  # fmt: skip


@pytest.mark.parametrize("role", sorted(EXPECTED))
def test_role_permission_matrix(role: str) -> None:
    assert permissions_for({role}) == EXPECTED[role]


def test_only_admin_can_manage_users() -> None:
    managers = {r for r, perms in EXPECTED.items() if P.USERS_MANAGE in perms}
    assert managers == {"ADMIN"}


def test_only_analysts_and_admin_see_work_queues() -> None:
    assert {r for r, perms in EXPECTED.items() if P.QUEUES_VIEW in perms} == {
        "ADMIN",
        "BGV_ANALYST",
    }


def test_auditor_is_read_only() -> None:
    assert not {p for p in EXPECTED["AUDITOR"] if p.value.endswith((":manage", ":use"))}


def test_multiple_roles_union() -> None:
    assert (
        permissions_for({"HR_RECRUITER", "AUDITOR"})
        == EXPECTED["HR_RECRUITER"] | EXPECTED["AUDITOR"]
    )


def test_only_hr_and_admin_manage_candidates_and_cases() -> None:
    for perm in (P.CANDIDATES_MANAGE, P.CASES_MANAGE, P.INTEGRATIONS_SYNC):
        assert {r for r, perms in EXPECTED.items() if perm in perms} == {"ADMIN", "HR_RECRUITER"}
