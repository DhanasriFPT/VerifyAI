"""Reports list: the preliminary reports of the caller's organization and their outcome mix."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome
from verifyai.modules.discrepancies.review_domain import ReportStatus


class FindingTypeCount(BaseModel):
    code: str = Field(description="Discrepancy code, e.g. EMPLOYMENT_END_DATE_MISMATCH.")
    title: str
    count: int = Field(description="Findings of this type across the reports counted.")


class ReportsSummary(BaseModel):
    """Counts for the caller's organization. Cancelled cases are excluded from every metric."""

    total_cases: int = Field(description="All cases except cancelled.")
    processing: int = Field(description="Cases with status AI_PROCESSING (documents being read).")
    reports: int = Field(description="Cases with a preliminary report the caller may read.")
    no_mismatch_detected: int = Field(description="Reports with outcome NO_MISMATCH_DETECTED.")
    review_required: int = Field(description="Reports with outcome REVIEW_REQUIRED.")
    incomplete: int = Field(description="Reports with outcome INCOMPLETE.")
    approved: int = Field(description="Reports approved by an analyst (human review completed).")
    awaiting_approval: int = Field(description="Draft reports awaiting analyst approval.")
    findings_by_type: list[FindingTypeCount] = Field(
        default_factory=list, description="Findings in these reports by type, most frequent first."
    )


class ReportListItem(BaseModel):
    report_id: uuid.UUID
    case_id: uuid.UUID
    case_reference: str
    candidate_name: str
    candidate_code: str
    case_status: CaseStatus
    outcome: PreliminaryOutcome = Field(description="Outcome stated in this report version.")
    report_status: ReportStatus = Field(description="DRAFT until an analyst approves it.")
    version_no: int
    findings: int = Field(description="Discrepancies listed in the report.")
    open_findings: int = Field(description="Discrepancies without a human decision.")
    case_created_at: datetime
    report_generated_at: datetime
    approved_at: datetime | None
    last_updated_at: datetime = Field(
        description="Latest of the case status change, report generation and approval."
    )
    is_synthetic: bool = Field(description="Synthetic demo/test candidate (example.com domain).")


class ReportsOverview(BaseModel):
    summary: ReportsSummary
    items: list[ReportListItem] = Field(description="Newest first; filtered by the query.")
