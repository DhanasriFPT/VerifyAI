"""Document intelligence tables.

* ``document_analyses`` / ``ocr_pages``: the original AI and OCR output for one document
  version. Write-once (database trigger).
* ``extracted_fields``: one row per expected field. The AI columns are immutable (trigger); only
  the review columns change.
* ``field_reviews``: append-only history of every human decision, including the original AI
  value, the corrected value, the reviewer, the reason and the time.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, UUIDPrimaryKey, Versioned
from verifyai.modules.intelligence.domain import (
    AnalysisStatus,
    DocumentClass,
    DocumentQuality,
    ReviewAction,
    ReviewStatus,
)


def _in(values: type[Any]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def _org() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )


def _now_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)


class DocumentAnalysis(UUIDPrimaryKey, Base):
    __tablename__ = "document_analyses"
    __table_args__ = (
        CheckConstraint(f"status IN ({_in(AnalysisStatus)})", name="status"),
        CheckConstraint(f"quality IN ({_in(DocumentQuality)})", name="quality"),
        CheckConstraint(f"classified_type IN ({_in(DocumentClass)})", name="classified_type"),
        CheckConstraint(
            f"extraction_type IS NULL OR extraction_type IN ({_in(DocumentClass)})",
            name="extraction_type",
        ),
        UniqueConstraint("version_id", "run_no"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False, index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_versions.id"), nullable=False
    )
    run_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    declared_type: Mapped[str] = mapped_column(String(48), nullable=False)
    quality: Mapped[str] = mapped_column(String(16), nullable=False)
    quality_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    quality_reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    quality_summary: Mapped[str] = mapped_column(Text, nullable=False)
    classified_type: Mapped[str] = mapped_column(String(48), nullable=False)
    classification_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    classification_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_type: Mapped[str | None] = mapped_column(String(48))
    ocr_engine: Mapped[str] = mapped_column(String(64), nullable=False)
    ocr_status: Mapped[str] = mapped_column(String(16), nullable=False)
    ocr_language: Mapped[str] = mapped_column(String(8), nullable=False)
    ocr_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_versions: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    input_digests: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    raw_ai_output: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    errors: Mapped[list[dict[str, str]]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _now_col()


class OcrPageRecord(UUIDPrimaryKey, Base):
    __tablename__ = "ocr_pages"
    __table_args__ = (UniqueConstraint("analysis_id", "page_no"),)

    organization_id: Mapped[uuid.UUID] = _org()
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_analyses.id"), nullable=False, index=True
    )
    page_no: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[float | None] = mapped_column(Float)
    height: Mapped[float | None] = mapped_column(Float)
    # [{"text", "confidence", "bbox": {"x","y","width","height"} | null}]
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)


class ExtractedField(UUIDPrimaryKey, Versioned, Base):
    __tablename__ = "extracted_fields"
    __table_args__ = (
        CheckConstraint(f"review_status IN ({_in(ReviewStatus)})", name="review_status"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        UniqueConstraint("analysis_id", "field_name"),
        Index("ix_extracted_fields_case_id_review_status", "case_id", "review_status"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_analyses.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    field_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # --- original AI output (immutable) ---
    value: Mapped[str | None] = mapped_column(Text)
    normalized_value: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    evidence_text: Mapped[str | None] = mapped_column(Text)
    bounding_box: Mapped[dict[str, float] | None] = mapped_column(JSONB)
    model_version: Mapped[str] = mapped_column(String(160), nullable=False)
    flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _now_col()
    # --- human review (current state; full history in field_reviews) ---
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=ReviewStatus.PENDING.value
    )
    reviewed_value: Mapped[str | None] = mapped_column(Text)
    reviewed_normalized_value: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FieldReview(UUIDPrimaryKey, Base):
    """Append-only record of a human review decision (write-once by trigger)."""

    __tablename__ = "field_reviews"
    __table_args__ = (
        CheckConstraint(f"action IN ({_in(ReviewAction)})", name="action"),
        CheckConstraint(f"from_status IN ({_in(ReviewStatus)})", name="from_status"),
        CheckConstraint(f"to_status IN ({_in(ReviewStatus)})", name="to_status"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False
    )
    field_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("extracted_fields.id"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    original_ai_value: Mapped[str | None] = mapped_column(Text)
    previous_value: Mapped[str | None] = mapped_column(Text)
    corrected_value: Mapped[str | None] = mapped_column(Text)
    corrected_normalized_value: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = _now_col()
