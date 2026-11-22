from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from verifyai.modules.cases.domain import CaseStatus, EvidenceType
from verifyai.modules.intelligence.domain import (
    AnalysisStatus,
    DocumentClass,
    DocumentQuality,
    ReviewAction,
    ReviewStatus,
)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: ReviewAction
    value: str | None = Field(
        default=None, max_length=500, description="Corrected value (required for EDIT only)."
    )
    reason: str | None = Field(
        default=None, max_length=500, description="Required for EDIT, REJECT and UNAVAILABLE."
    )
    expected_version: int = Field(ge=1, description="The field version the reviewer saw.")

    @field_validator("value", "reason")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = " ".join(v.split())
        if any(not ch.isprintable() for ch in v):
            raise ValueError("Contains characters that are not allowed")
        return v or None


class FieldReviewOut(BaseModel):
    id: uuid.UUID
    action: ReviewAction
    from_status: ReviewStatus
    to_status: ReviewStatus
    original_ai_value: str | None
    previous_value: str | None
    corrected_value: str | None
    reason: str | None
    reviewer_id: uuid.UUID
    reviewer_name: str | None
    created_at: datetime


class ExtractedFieldOut(BaseModel):
    """One extracted field: the original AI output plus the current human review state."""

    id: uuid.UUID
    document_id: uuid.UUID
    field_name: str
    label: str
    kind: str
    value: str | None = Field(description="Original AI value (never changed by reviews).")
    normalized_value: str | None
    confidence: float
    page: int | None
    evidence_text: str | None
    bounding_box: dict[str, float] | None
    model_version: str
    flags: list[str]
    review_status: ReviewStatus
    reviewed_value: str | None
    reviewed_normalized_value: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    version: int
    history: list[FieldReviewOut]


class OcrLineOut(BaseModel):
    text: str
    confidence: float
    bbox: dict[str, float] | None


class OcrPageOut(BaseModel):
    page_no: int
    text: str
    language: str
    confidence: float
    width: float | None
    height: float | None
    lines: list[OcrLineOut]


class AnalysisOut(BaseModel):
    id: uuid.UUID
    status: AnalysisStatus
    declared_type: EvidenceType
    quality: DocumentQuality
    quality_confidence: float
    quality_reasons: list[str]
    quality_summary: str
    classified_type: DocumentClass
    classification_confidence: float
    classification_rationale: str
    type_mismatch: bool = Field(description="The classified type differs from the declared type.")
    extraction_type: DocumentClass | None
    ocr_engine: str
    ocr_status: str
    ocr_language: str
    ocr_confidence: float
    page_count: int
    provider: str
    model_id: str
    prompt_versions: dict[str, str]
    errors: list[dict[str, Any]]
    created_at: datetime


class AnalysedDocument(BaseModel):
    id: uuid.UUID
    document_type: EvidenceType
    label: str
    version_id: uuid.UUID
    version_no: int
    original_filename: str
    content_type: str
    size_bytes: int


class DocumentAnalysisDetail(BaseModel):
    case_status: CaseStatus
    can_review: bool
    document: AnalysedDocument
    analysis: AnalysisOut | None
    pages: list[OcrPageOut]
    fields: list[ExtractedFieldOut]


class DocumentIntelligenceSummary(BaseModel):
    document_id: uuid.UUID
    document_type: EvidenceType
    label: str
    original_filename: str
    version_no: int
    analysis_id: uuid.UUID | None
    analysis_status: AnalysisStatus | None
    quality: DocumentQuality | None
    classified_type: DocumentClass | None
    classification_confidence: float | None
    type_mismatch: bool
    fields_total: int
    fields_found: int
    fields_reviewed: int


class CaseIntelligence(BaseModel):
    case_status: CaseStatus
    can_review: bool
    documents: list[DocumentIntelligenceSummary]


class ProcessingRequested(BaseModel):
    status: str
