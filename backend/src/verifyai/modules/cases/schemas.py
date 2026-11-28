from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome


class DashboardSummary(BaseModel):
    """Case counts for the caller's organization. Cancelled cases are excluded from every metric."""

    total_cases: int = Field(description="All cases except cancelled.")
    awaiting_consent: int = Field(description="Status INVITED or CONSENT_PENDING.")
    awaiting_documents: int = Field(description="Status INFORMATION_PENDING or DOCUMENTS_PENDING.")
    ai_processing: int = Field(description="Status AI_PROCESSING.")
    extraction_review: int = Field(description="Status EXTRACTION_REVIEW.")
    review_required: int = Field(
        description="Open cases whose preliminary outcome is REVIEW_REQUIRED."
    )
    clarification_pending: int = Field(description="Status CLARIFICATION_REQUIRED.")
    ready_for_human_verification: int = Field(
        description="Status READY_FOR_AUTHORITATIVE_VERIFICATION."
    )
    completed_preliminary_reviews: int = Field(description="Status PRELIMINARY_REVIEW_COMPLETED.")
    no_mismatch_detected: int = Field(
        default=0, description="Open cases whose preliminary outcome is NO_MISMATCH_DETECTED."
    )
    incomplete: int = Field(
        default=0, description="Open cases whose preliminary outcome is INCOMPLETE."
    )
    documents_requiring_review: int = Field(
        default=0,
        description="Current documents of open cases with extracted values awaiting human review "
        "or a reading-quality issue (low quality, incomplete, unreadable).",
    )


class QueueItem(BaseModel):
    case_id: uuid.UUID
    case_reference: str
    candidate_name: str
    status: CaseStatus
    preliminary_outcome: PreliminaryOutcome | None = Field(
        description="null means the preliminary review has not started."
    )
    assigned_analyst_name: str | None
    status_changed_at: datetime


class AnalystQueues(BaseModel):
    my_queue: list[QueueItem] = Field(description="Assigned to me and awaiting analyst action.")
    unassigned: list[QueueItem] = Field(description="Awaiting analyst action, not yet assigned.")
    awaiting_candidate: list[QueueItem] = Field(
        description="Clarification requested from the candidate."
    )


# --- Milestone 7: dashboard overview panels ------------------------------------------------------


class RecentCase(QueueItem):
    pass


class QualityIssue(BaseModel):
    case_id: uuid.UUID
    case_reference: str
    document_id: uuid.UUID
    document_label: str
    quality: str


class DocumentQualityPanel(BaseModel):
    counts: dict[str, int] = Field(
        description="Current documents of open cases by reading quality."
    )
    issues: list[QualityIssue]


class OpenDiscrepanciesPanel(BaseModel):
    total: int = Field(description="Discrepancies of open cases with no human decision yet.")
    cases: int
    by_code: dict[str, int]


class ProcessingPanel(BaseModel):
    cases_queued: int
    oldest_queued_minutes: int | None
    analyses_last_7_days_completed: int
    analyses_last_7_days_with_errors: int
    analyses_last_7_days_failed: int
    documents_awaiting_analysis: int


AttentionReason = Literal[
    "REVIEW_REQUIRED", "INCOMPLETE", "CLARIFICATION_PENDING", "EXTRACTION_REVIEW", "OVERDUE"
]


class AttentionCase(QueueItem):
    reason: AttentionReason = Field(description="Why the case needs attention (most important).")
    due_date: date | None


class ReviewerActivity(BaseModel):
    occurred_at: datetime
    action: str = Field(description="Audit action code, e.g. report.approved.")
    actor_name: str | None
    case_id: uuid.UUID
    case_reference: str


class DashboardOverview(BaseModel):
    """Panels the caller is not permitted to see are null."""

    recent_cases: list[RecentCase] | None
    document_quality: DocumentQualityPanel | None
    open_discrepancies: OpenDiscrepanciesPanel | None
    processing_status: ProcessingPanel | None
    attention_cases: list[AttentionCase] | None = None
    reviewer_activity: list[ReviewerActivity] | None = None
