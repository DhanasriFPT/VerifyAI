"""Candidate documents and their immutable versions.

A ``CandidateDocument`` is a checklist entry (e.g. "Experience letter for employer X"). Each file
uploaded for it is a ``DocumentVersion``. Versions are write-once (database trigger): original
files are never overwritten or deleted; a replacement is a new version.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, UUIDPrimaryKey
from verifyai.modules.cases.domain import EvidenceType

_EVIDENCE_VALUES = ", ".join(f"'{e.value}'" for e in EvidenceType)


class CandidateDocument(UUIDPrimaryKey, Base):
    __tablename__ = "candidate_documents"
    __table_args__ = (
        CheckConstraint(f"document_type IN ({_EVIDENCE_VALUES})", name="document_type"),
        CheckConstraint(
            "employment_id IS NULL OR education_id IS NULL", name="single_related_entry"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False, index=True
    )
    document_type: Mapped[str] = mapped_column(String(48), nullable=False)
    employment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_employments.id")
    )
    education_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_educations.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(UUIDPrimaryKey, Base):
    """One stored file. Write-once: UPDATE and DELETE are rejected by a database trigger."""

    __tablename__ = "document_versions"
    __table_args__ = (
        CheckConstraint(
            "content_type IN ('application/pdf','image/png','image/jpeg')", name="content_type"
        ),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("scan_status IN ('CLEAN')", name="scan_status"),
        CheckConstraint("uploaded_by_type IN ('CANDIDATE','USER')", name="uploaded_by_type"),
        UniqueConstraint("document_id", "version_no"),
        Index("ix_document_versions_case_id_sha256", "case_id", "sha256"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_documents.id"), nullable=False, index=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    encryption: Mapped[str] = mapped_column(String(32), nullable=False)
    encryption_key_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # Only files that passed the malware scan are stored, so CLEAN is the only stored state.
    scan_status: Mapped[str] = mapped_column(String(16), nullable=False)
    scan_engine: Mapped[str] = mapped_column(String(64), nullable=False)
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    uploaded_by_type: Mapped[str] = mapped_column(String(16), nullable=False)
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
