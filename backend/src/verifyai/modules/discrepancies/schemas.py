from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome
from verifyai.modules.discrepancies.review_schemas import ReviewWorkspace


class EvidenceRefOut(BaseModel):
    source: str
    label: str
    value: str | None
    field_name: str | None
    entity_type: str | None
    entity_id: str | None
    document_id: str | None
    document_type: str | None
    field_id: str | None
    page: int | None
    evidence_text: str | None
    review_status: str | None
    confidence: float | None = Field(
        default=None, description="Extraction confidence 0..1 (absent in older runs)."
    )


class DiscrepancyOut(BaseModel):
    id: uuid.UUID
    code: str
    impact: str
    subject_type: str
    subject_id: str | None
    field_name: str | None
    rule_id: str
    title: str
    explanation: str
    evidence: list[EvidenceRefOut] = Field(min_length=1)
    severity: str | None = Field(
        None, description="INFORMATIONAL, LOW, MEDIUM or HIGH (never a verdict)"
    )
    recommended_action: str | None = None
    details: dict[str, Any] | None = Field(
        None, description="Declared and document values, normalised forms, difference, sources"
    )


class MatrixCellOut(BaseModel):
    column: str
    value: str | None
    match: str
    normalized: str | None
    mappings: list[str]
    document_id: str | None
    field_id: str | None
    review_status: str | None
    confidence: float | None = Field(
        default=None, description="Extraction confidence 0..1 (absent in runs before v2)."
    )


class MatrixRowOut(BaseModel):
    key: str
    label: str
    result: str
    codes: list[str]
    cells: list[MatrixCellOut]
    reason: str = Field(default="", description="Why the row has its result, in plain words.")


class MatrixColumnOut(BaseModel):
    key: str
    label: str
    source: str
    document_id: str | None
    document_type: str | None


class MatrixSectionOut(BaseModel):
    key: str
    title: str
    subject_type: str
    subject_id: str | None
    columns: list[MatrixColumnOut]
    rows: list[MatrixRowOut]


class ComparisonRunOut(BaseModel):
    id: uuid.UUID
    run_no: int
    ruleset_version: str
    trigger: str
    outcome: PreliminaryOutcome
    summary: dict[str, Any]
    input_digest: str
    triggered_by_name: str | None
    created_at: datetime
    sections: list[MatrixSectionOut]
    discrepancies: list[DiscrepancyOut]


class PreliminaryReview(BaseModel):
    case_status: CaseStatus
    preliminary_outcome: PreliminaryOutcome | None
    can_complete_extraction_review: bool = Field(
        description="The actor may complete extraction review now (case in EXTRACTION_REVIEW)."
    )
    can_rerun: bool
    pending_values: int = Field(description="Extracted values still awaiting a human decision.")
    run: ComparisonRunOut | None
    review: ReviewWorkspace | None = Field(
        default=None, description="Human review state of the latest run's discrepancies."
    )
