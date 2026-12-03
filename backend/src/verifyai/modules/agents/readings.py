"""What the existing document pipeline (OCR, classification, extraction) read from each document.

Nothing is read again here: the agents use the stored results, so a document is always reported
the same way everywhere. Raw OCR text and raw AI output are never loaded.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from verifyai.core.masking import mask_identifiers
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.discrepancies.evidence import _current_analyses, _fields
from verifyai.modules.intelligence.domain import FIELD_SPECS, FieldKind


@dataclass(frozen=True)
class FieldReading:
    field_id: str
    name: str
    kind: str
    value: str | None  # as read by the machine, identifiers masked
    normalized: str | None
    confidence: float
    page: int | None = None
    flags: tuple[str, ...] = ()
    review_status: str = "PENDING"

    @property
    def label(self) -> str:
        spec = FIELD_SPECS.get(self.name)
        return spec.label if spec else self.name


@dataclass(frozen=True)
class DocumentReading:
    document_id: str
    version_id: str
    submitted_as: EvidenceType
    analysis_id: str | None = None  # None: not read yet
    status: str | None = None
    quality: str | None = None
    quality_reasons: tuple[str, ...] = ()
    detected_type: str | None = None
    detection_confidence: float = 0.0
    ocr_engine: str | None = None
    ocr_status: str | None = None
    ocr_confidence: float = 0.0
    page_count: int = 0
    model: str | None = None
    failed_stages: tuple[str, ...] = ()
    fields: tuple[FieldReading, ...] = ()

    @property
    def label(self) -> str:
        return EVIDENCE_CATALOGUE[self.submitted_as][1]


def load_readings(db: Session, case_id: uuid.UUID) -> tuple[DocumentReading, ...]:
    """Current version of each submitted document (the same documents the comparison uses)."""
    out = []
    for doc, version, a in _current_analyses(db, case_id):
        base = {
            "document_id": str(doc.id),
            "version_id": str(version.id),
            "submitted_as": EvidenceType(doc.document_type),
        }
        if a is None:
            out.append(DocumentReading(**base))  # type: ignore[arg-type]
            continue
        fields = tuple(
            FieldReading(
                field_id=str(f.id), name=f.field_name, kind=f.field_kind,
                value=mask_identifiers(f.value) if f.value else None,
                normalized=mask_identifiers(f.normalized_value) if f.normalized_value else None,
                confidence=f.confidence, page=f.page, flags=tuple(f.flags),
                review_status=f.review_status,
            )
            for f in _fields(db, a)
        )  # fmt: skip
        out.append(
            DocumentReading(
                **base,  # type: ignore[arg-type]
                analysis_id=str(a.id), status=a.status, quality=a.quality,
                quality_reasons=tuple(a.quality_reasons), detected_type=a.classified_type,
                detection_confidence=a.classification_confidence, ocr_engine=a.ocr_engine,
                ocr_status=a.ocr_status, ocr_confidence=a.ocr_confidence,
                page_count=a.page_count, model=f"{a.provider}:{a.model_id}",
                failed_stages=tuple(sorted({e.get("stage", "") for e in a.errors})),
                fields=fields,
            )
        )  # fmt: skip
    return tuple(out)


def output_value(f: FieldReading) -> str | None:
    """Dates and years in standard form (2021-03-01); everything else as written."""
    standard = f.kind in (FieldKind.DATE.value, FieldKind.YEAR.value, FieldKind.PERIOD.value)
    return (f.normalized or f.value) if standard else f.value
