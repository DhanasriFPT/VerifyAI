from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from verifyai.modules.cases.domain import (
    CaseStatus,
    EvidenceArea,
    EvidenceType,
    PreliminaryOutcome,
)

CaseAction = Literal["invite", "resend_invitation", "edit_requirements", "assign", "cancel"]
InvitationState = Literal[
    "NOT_SENT",
    "SEND_PENDING",
    "SENT",
    "SEND_FAILED",
    "ACCEPTED",
    "EXPIRED",
    "REVOKED",
    "ACTIVE",
    "USED",
]
DeliveryStatusOut = Literal[
    "PENDING",
    "ACCEPTED_BY_PROVIDER",
    "CAPTURED_DEV",
    "DELIVERED",
    "FAILED",
    "UNKNOWN",
    "NOT_APPLICABLE",
]
EmailMode = Literal["DEVELOPMENT", "PROVIDER"]
DeliveryModeOut = Literal["DEVELOPMENT", "PROVIDER", "MANUAL"]


def _unique_evidence(v: list[EvidenceType]) -> list[EvidenceType]:
    if len(set(v)) != len(v):
        raise ValueError("Each evidence type can be selected once")
    return sorted(v)


class UserRef(BaseModel):
    id: uuid.UUID
    full_name: str


class CaseCreate(BaseModel):
    candidate_id: uuid.UUID
    due_date: date
    required_evidence: list[EvidenceType] = Field(min_length=1)
    assigned_analyst_id: uuid.UUID | None = None
    assigned_hr_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the creating HR recruiter."
    )

    _evidence = field_validator("required_evidence")(_unique_evidence)


class RequirementsUpdate(BaseModel):
    required_evidence: list[EvidenceType] = Field(min_length=1)

    _evidence = field_validator("required_evidence")(_unique_evidence)


class AssignmentUpdate(BaseModel):
    """Only fields present in the request are changed; null unassigns the analyst."""

    assigned_analyst_id: uuid.UUID | None = None
    assigned_hr_id: uuid.UUID | None = None


class CancelRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 5:
            raise ValueError("Give a reason of at least 5 characters")
        return v


class EvidenceRequirementOut(BaseModel):
    document_type: EvidenceType
    area: EvidenceArea
    label: str


class InvitationOut(BaseModel):
    state: InvitationState
    sent_at: datetime | None = None
    expires_at: datetime | None = None
    sent_to: str | None = Field(default=None, description="Recipient email address.")
    delivery_status: DeliveryStatusOut | None = Field(
        default=None,
        description="ACCEPTED_BY_PROVIDER = a mail server accepted it for delivery; "
        "CAPTURED_DEV = written to the local development mailbox only (not delivered); "
        "NOT_APPLICABLE = a manually shared link (nothing emailed).",
    )
    delivery_mode: DeliveryModeOut | None = None


class CaseSummary(BaseModel):
    id: uuid.UUID
    case_reference: str
    status: CaseStatus
    preliminary_outcome: PreliminaryOutcome | None
    candidate_id: uuid.UUID
    candidate_code: str
    candidate_name: str
    assigned_hr: UserRef | None
    assigned_analyst: UserRef | None
    due_date: date | None
    created_at: datetime
    status_changed_at: datetime


class CasePage(BaseModel):
    items: list[CaseSummary]
    next_cursor: str | None


class CaseCandidate(BaseModel):
    id: uuid.UUID
    candidate_code: str
    full_name: str
    email: str
    phone: str | None
    position: str | None
    department: str | None
    location: str | None
    expected_joining_date: date | None
    zoho_employee_id: str | None = Field(
        default=None, description="Zoho People employee ID when imported from Zoho People."
    )


class ConsentSummary(BaseModel):
    state: Literal["GIVEN", "WITHDRAWN"]
    notice_version: str
    purpose: str
    given_at: datetime
    withdrawn_at: datetime | None = None


class CaseDetail(CaseSummary):
    candidate: CaseCandidate
    required_evidence: list[EvidenceRequirementOut]
    invitation: InvitationOut
    cancellation_reason: str | None
    cancelled_at: datetime | None
    consent: ConsentSummary | None = Field(
        description="Latest candidate consent record (null = consent not yet given)."
    )
    information_completed_at: datetime | None
    submitted_at: datetime | None
    allowed_actions: list[CaseAction]
    version: int


class ActivityItem(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    action: str
    actor_type: str
    actor_name: str | None
    # Role codes of a staff actor (e.g. HR_RECRUITER, BGV_ANALYST); empty for candidates, the
    # system and AI. Additive: lets the timeline be filtered by who acted.
    actor_roles: list[str] = []
    outcome: str
    details: dict[str, Any]


class EvidenceTypeOut(BaseModel):
    document_type: EvidenceType
    area: EvidenceArea
    label: str


class CaseOptions(BaseModel):
    """Reference data for case forms (assignable staff in the caller's organization)."""

    evidence_types: list[EvidenceTypeOut]
    analysts: list[UserRef]
    hr_recruiters: list[UserRef]
    email_mode: EmailMode = Field(
        description="DEVELOPMENT = invitation emails are captured locally and never reach the "
        "candidate; PROVIDER = emails are handed to the configured mail provider."
    )
    invitation_ttl_hours: int
