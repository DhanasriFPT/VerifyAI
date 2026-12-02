from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from verifyai.modules.cases.domain import CaseStatus, EvidenceType, PreliminaryOutcome
from verifyai.modules.discrepancies.review_domain import (
    FindingDecision,
    NoteKind,
    ReportStatus,
    ResolutionType,
    ReviewState,
)


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    # Keep paragraph breaks, normalise other whitespace; refuse control characters.
    lines = [" ".join(line.split()) for line in v.replace("\r\n", "\n").split("\n")]
    out = "\n".join(lines).strip()
    if any(not ch.isprintable() and ch != "\n" for ch in out):
        raise ValueError("Contains characters that are not allowed")
    return out or None


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- staff input -------------------------------------------------------------------------------


class ResolutionIn(_In):
    resolution: ResolutionType
    note: str = Field(max_length=2000, description="Why this decision was made (10+ characters).")
    expected_version: int = Field(
        ge=0, description="Number of decisions the reviewer saw (0 when none) - optimistic lock."
    )

    _n = field_validator("note")(_clean)


class ReviewNoteIn(_In):
    kind: NoteKind = Field(description="COMMENT (internal note) or ESCALATION (refer to admin).")
    note: str = Field(max_length=2000, description="10+ characters. Never shown to the candidate.")

    _n = field_validator("note")(_clean)


class ClarificationIn(_In):
    discrepancy_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    message: str = Field(
        max_length=2000, description="Shown to the candidate. Neutral wording only."
    )

    _m = field_validator("message")(_clean)


class ReportApprovalIn(_In):
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="The version reviewed.")
    confirm: Literal[True] = Field(
        description="The analyst confirms they reviewed the report and its evidence."
    )


# --- staff output ------------------------------------------------------------------------------


class ExplanationOut(BaseModel):
    text: str
    source: Literal["AI", "TEMPLATE"]
    provider: str
    model_id: str
    prompt_version: str
    fallback_reason: str | None
    created_at: datetime


class ResolutionOut(BaseModel):
    id: uuid.UUID
    version_no: int
    resolution: ResolutionType
    label: str
    finding_decision: FindingDecision = Field(
        description="STANDS: the difference stands (follow-up). CLEARED: cleared by the analyst."
    )
    note: str
    resolved_by_name: str | None
    created_at: datetime


class ReviewNoteOut(BaseModel):
    id: uuid.UUID
    kind: NoteKind
    label: str
    note: str
    created_by_name: str | None
    created_at: datetime


class DiscrepancyReviewOut(BaseModel):
    discrepancy_id: uuid.UUID
    state: ReviewState
    resolution: ResolutionOut | None
    history: list[ResolutionOut]
    explanation: ExplanationOut | None
    clarification_request_ids: list[uuid.UUID]
    notes: list[ReviewNoteOut] = Field(description="Comments and escalations, newest first.")
    escalated: bool = Field(description="An escalation waits for an administrator's decision.")
    can_decide: bool = Field(
        description="The viewer may accept or reject the finding (escalated: administrators only)."
    )


class AttachmentOut(BaseModel):
    document_id: uuid.UUID
    document_type: EvidenceType
    label: str
    original_filename: str
    version_id: uuid.UUID
    uploaded_at: datetime


class ClarificationOut(BaseModel):
    id: uuid.UUID
    discrepancy_ids: list[uuid.UUID]
    message: str
    requested_by_name: str | None
    created_at: datetime
    status: Literal["OPEN", "RESPONDED"]
    response_text: str | None
    responded_at: datetime | None
    attachments: list[AttachmentOut]


class ReportBrief(BaseModel):
    id: uuid.UUID
    version_no: int
    status: ReportStatus
    outcome: PreliminaryOutcome
    created_at: datetime


class ReviewWorkspace(BaseModel):
    can_act: bool = Field(description="May resolve, request clarification, explain, report.")
    discrepancies: list[DiscrepancyReviewOut]
    section_explanations: dict[str, ExplanationOut]
    clarifications: list[ClarificationOut]
    open_count: int = Field(
        description="Discrepancies that still need a decision (incl. escalated)."
    )
    follow_up_count: int
    escalated_count: int
    reviewed_outcome: PreliminaryOutcome = Field(
        description="Outcome implied by current human decisions (set on the case on approval)."
    )
    latest_report: ReportBrief | None


class ExplanationsGenerated(BaseModel):
    generated: int
    template_fallbacks: int


class ReportOut(BaseModel):
    id: uuid.UUID
    version_no: int
    status: ReportStatus
    outcome: PreliminaryOutcome
    content: dict[str, Any]
    content_sha256: str
    generated_by_name: str | None
    created_at: datetime
    approved_by_name: str | None
    approved_at: datetime | None
    approval_statement: str | None
    is_latest: bool
    is_current: bool = Field(description="Content still matches the case's current review state.")
    can_approve: bool
    case_status: CaseStatus


class ReportView(BaseModel):
    report: ReportOut | None
    can_generate: bool
    open_count: int


# --- candidate ---------------------------------------------------------------------------------


class CandidateClarificationOut(BaseModel):
    id: uuid.UUID
    message: str
    created_at: datetime
    status: Literal["OPEN", "RESPONDED"]
    response_text: str | None
    responded_at: datetime | None
    attachments: list[AttachmentOut]
    can_respond: bool


class ClarificationResponseIn(_In):
    response_text: str = Field(max_length=4000)

    _r = field_validator("response_text")(_clean)
