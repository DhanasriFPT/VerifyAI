"""Internal reference templates (versioned).

A template is an organisation's own reference sample of a document layout: synthetic demo
templates, templates voluntarily supplied by the organisation or (with permission) by a
candidate's organisation, or internally approved samples. Templates are never obtained from
government websites or systems. Each version is a new row; only the retirement fields of a row
can change afterwards (column-level grant).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, UUIDPrimaryKey


class TemplateSource(StrEnum):
    SYNTHETIC_DEMO = "SYNTHETIC_DEMO"
    ORGANIZATION_SUPPLIED = "ORGANIZATION_SUPPLIED"
    ISSUER_SUPPLIED_WITH_PERMISSION = "ISSUER_SUPPLIED_WITH_PERMISSION"
    INTERNAL_APPROVED_SAMPLE = "INTERNAL_APPROVED_SAMPLE"


class TemplateStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


SOURCE_LABEL: dict[TemplateSource, str] = {
    TemplateSource.SYNTHETIC_DEMO: "Synthetic template created for demonstration",
    TemplateSource.ORGANIZATION_SUPPLIED: "Supplied voluntarily by our organisation",
    TemplateSource.ISSUER_SUPPLIED_WITH_PERMISSION: (
        "Supplied by the candidate's organisation, with permission"
    ),
    TemplateSource.INTERNAL_APPROVED_SAMPLE: "Internally approved sample document",
}


def _in(values: Any) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


class ReferenceTemplate(UUIDPrimaryKey, Base):
    __tablename__ = "reference_templates"
    __table_args__ = (
        CheckConstraint(f"source IN ({_in(TemplateSource)})", name="source"),
        CheckConstraint(f"status IN ({_in(TemplateStatus)})", name="status"),
        CheckConstraint("version_no >= 1", name="version_no"),
        CheckConstraint("jsonb_typeof(regions) = 'array'", name="regions_array"),
        UniqueConstraint("organization_id", "template_key", "version_no"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True
    )
    template_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    issuer_name: Mapped[str | None] = mapped_column(String(160))
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    source_note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    image_storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    image_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    sample_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    sample_content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    image_width: Mapped[int] = mapped_column(Integer, nullable=False)
    image_height: Mapped[int] = mapped_column(Integer, nullable=False)
    regions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    expected_labels: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    label_positions: Mapped[dict[str, list[float]]] = mapped_column(JSONB, nullable=False)
    fonts: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
