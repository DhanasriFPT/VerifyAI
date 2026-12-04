"""Role codes and role -> permission mapping (RBAC).

Roles are stored in the database (reference data); the permissions they grant are defined here so
they are versioned with the code and covered by tests. Case-level attribute checks (assignment,
case ownership) are added with the case workflow.
"""

from __future__ import annotations

from enum import StrEnum


class RoleCode(StrEnum):
    ADMIN = "ADMIN"
    HR_RECRUITER = "HR_RECRUITER"
    BGV_ANALYST = "BGV_ANALYST"
    CANDIDATE = "CANDIDATE"
    AUDITOR = "AUDITOR"


class Permission(StrEnum):
    STAFF_PORTAL = "staff_portal:access"
    DASHBOARD_VIEW = "dashboard:view"
    QUEUES_VIEW = "queues:view"
    CANDIDATES_READ = "candidates:read"
    CANDIDATES_MANAGE = "candidates:manage"
    # Preview/import employees from a connected HR system (Zoho People).
    CANDIDATES_IMPORT = "candidates:import"
    CASES_READ = "cases:read"
    CASES_MANAGE = "cases:manage"
    DOCUMENTS_READ = "documents:read"
    REVIEWS_READ = "reviews:read"
    # Record human decisions on AI-extracted fields (approve/edit/reject/unavailable).
    REVIEWS_MANAGE = "reviews:manage"
    DISCREPANCIES_READ = "discrepancies:read"
    ASSISTANT_USE = "assistant:use"
    # Ask the VerifyAI Assistant. What it may answer depends on the case permissions of the person.
    CHAT_ACCESS = "chat:access"
    # Health and usage numbers of the assistant (no case content).
    CHAT_MANAGE = "chat:manage"
    # Guides the assistant may quote: add, approve, retire.
    KNOWLEDGE_MANAGE = "knowledge:manage"
    REPORTS_READ = "reports:read"
    USERS_READ = "users:read"
    USERS_MANAGE = "users:manage"
    AUDIT_READ = "audit:read"
    # Internal reference templates (organisation samples used for layout comparison).
    TEMPLATES_READ = "templates:read"
    TEMPLATES_MANAGE = "templates:manage"
    # External HR-system integrations (Zoho People): settings, connection, sync history.
    INTEGRATIONS_READ = "integrations:read"
    INTEGRATIONS_MANAGE = "integrations:manage"
    # Send a case's preliminary BGV status to the linked HR system (Zoho People).
    INTEGRATIONS_SYNC = "integrations:sync"


STAFF_ROLES = frozenset(
    {RoleCode.ADMIN, RoleCode.HR_RECRUITER, RoleCode.BGV_ANALYST, RoleCode.AUDITOR}
)

_STAFF_BASE = frozenset(
    {Permission.STAFF_PORTAL, Permission.DASHBOARD_VIEW, Permission.CHAT_ACCESS}
)

ROLE_PERMISSIONS: dict[RoleCode, frozenset[Permission]] = {
    # Administrators manage users/configuration and can see every work area.
    RoleCode.ADMIN: frozenset(Permission),
    # HR creates candidates/cases and tracks progress; reads approved preliminary reports.
    RoleCode.HR_RECRUITER: _STAFF_BASE
    | {
        Permission.CANDIDATES_READ,
        Permission.CANDIDATES_MANAGE,
        Permission.CANDIDATES_IMPORT,
        Permission.CASES_READ,
        Permission.CASES_MANAGE,
        Permission.REPORTS_READ,
        Permission.INTEGRATIONS_SYNC,
    },
    # Analysts work the review queues: documents, extraction, discrepancies, reports, assistant.
    RoleCode.BGV_ANALYST: _STAFF_BASE
    | {
        Permission.QUEUES_VIEW,
        Permission.CANDIDATES_READ,
        Permission.CASES_READ,
        Permission.DOCUMENTS_READ,
        Permission.REVIEWS_READ,
        Permission.REVIEWS_MANAGE,
        Permission.DISCREPANCIES_READ,
        Permission.ASSISTANT_USE,
        Permission.REPORTS_READ,
        Permission.TEMPLATES_READ,
        Permission.TEMPLATES_MANAGE,
    },
    # Auditors have read-only access to case evidence and the immutable audit history.
    RoleCode.AUDITOR: _STAFF_BASE
    | {
        Permission.CASES_READ,
        Permission.DOCUMENTS_READ,
        Permission.DISCREPANCIES_READ,
        Permission.REPORTS_READ,
        Permission.AUDIT_READ,
        Permission.TEMPLATES_READ,
        Permission.INTEGRATIONS_READ,
    },
    # Candidates use the separate, case-scoped candidate portal (invitation-based).
    RoleCode.CANDIDATE: frozenset(),
}


def permissions_for(roles: set[str] | frozenset[str]) -> frozenset[Permission]:
    granted: set[Permission] = set()
    for role in roles:
        try:
            granted |= ROLE_PERMISSIONS[RoleCode(role)]
        except ValueError:
            continue  # unknown role codes grant nothing
    return frozenset(granted)
