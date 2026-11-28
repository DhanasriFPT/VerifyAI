"""Organisation-wide work lists (read-only, tenant-scoped by row-level security).

* Documents: one row per current document version, with its case, malware-scan state, the
  latest automated reading and the latest screening result.
* Discrepancies: the findings of each case's latest comparison run, with their review state
  (the latest human decision) and the deterministic assessment.

Nothing here decides or re-derives a result: every value comes from stored records.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.discrepancies.enrichment import Assessment, assess
from verifyai.modules.discrepancies.models import ComparisonRun, Discrepancy
from verifyai.modules.discrepancies.review_domain import ResolutionType, review_state
from verifyai.modules.discrepancies.review_models import DiscrepancyResolution
from verifyai.modules.discrepancies.rules import (
    DiscrepancyCode,
    EvidenceRef,
    EvidenceSource,
    Finding,
    Impact,
    SubjectType,
)
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.intelligence.models import DocumentAnalysis
from verifyai.modules.screening.models import DocumentScreeningFinding, DocumentScreeningRun

LIST_LIMIT = 500
ATTENTION_RESULTS = ("SUSPICIOUS_INDICATORS_DETECTED", "MANUAL_REVIEW_REQUIRED")
QUALITY_ISSUES = ("LOW_QUALITY", "INCOMPLETE", "UNREADABLE")
SEVERITY_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "INFORMATIONAL": 0}


def _label(document_type: str) -> str:
    try:
        return EVIDENCE_CATALOGUE[EvidenceType(document_type)][1]
    except ValueError:
        return document_type


# --- documents -----------------------------------------------------------------------------------


class DocumentRow(BaseModel):
    document_id: uuid.UUID
    case_id: uuid.UUID
    case_reference: str
    candidate_name: str
    case_status: str
    document_type: str
    document_label: str
    filename: str
    content_type: str
    size_bytes: int
    version_no: int
    uploaded_at: datetime
    uploaded_by: Literal["CANDIDATE", "USER"]
    scan: Literal["CLEAN", "DEVELOPMENT_SCANNER"]
    reading_status: str | None  # None: not read yet
    reading_quality: str | None
    screening_result: str | None  # None: not screened yet
    screening_indicators: int  # findings above INFORMATIONAL in the latest run
    screened_at: datetime | None


class DocumentsSummary(BaseModel):
    total: int
    needs_attention: int
    reading_issues: int
    not_screened: int
    by_type: dict[str, int]


class DocumentsOverview(BaseModel):
    summary: DocumentsSummary
    items: list[DocumentRow]


def documents_overview(
    db: Session,
    *,
    q: str | None = None,
    document_type: str | None = None,
    view: Literal["all", "attention", "reading", "not_screened"] = "all",
) -> DocumentsOverview:
    current = select(
        DocumentVersion.id,
        func.row_number()
        .over(partition_by=DocumentVersion.document_id, order_by=DocumentVersion.version_no.desc())
        .label("rn"),
    ).subquery()
    reading = select(
        DocumentAnalysis.version_id,
        DocumentAnalysis.status,
        DocumentAnalysis.quality,
        func.row_number()
        .over(partition_by=DocumentAnalysis.version_id, order_by=DocumentAnalysis.run_no.desc())
        .label("rn"),
    ).subquery()
    screening = select(
        DocumentScreeningRun.id,
        DocumentScreeningRun.version_id,
        DocumentScreeningRun.overall_result,
        DocumentScreeningRun.completed_at,
        func.row_number()
        .over(
            partition_by=DocumentScreeningRun.version_id,
            order_by=DocumentScreeningRun.run_no.desc(),
        )
        .label("rn"),
    ).subquery()
    indicators = (
        select(DocumentScreeningFinding.run_id, func.count().label("n"))
        .where(DocumentScreeningFinding.severity != "INFORMATIONAL")
        .group_by(DocumentScreeningFinding.run_id)
        .subquery()
    )
    stmt = (
        select(
            CandidateDocument.id.label("document_id"),
            BgvCase.id.label("case_id"),
            BgvCase.case_reference,
            Candidate.full_name.label("candidate_name"),
            BgvCase.status.label("case_status"),
            CandidateDocument.document_type,
            DocumentVersion.original_filename,
            DocumentVersion.content_type,
            DocumentVersion.size_bytes,
            DocumentVersion.version_no,
            DocumentVersion.uploaded_at,
            DocumentVersion.uploaded_by_type,
            DocumentVersion.scan_engine,
            reading.c.status.label("reading_status"),
            reading.c.quality.label("reading_quality"),
            screening.c.overall_result,
            screening.c.completed_at,
            indicators.c.n,
        )
        .join(DocumentVersion, DocumentVersion.document_id == CandidateDocument.id)
        .join(current, (current.c.id == DocumentVersion.id) & (current.c.rn == 1))
        .join(BgvCase, BgvCase.id == CandidateDocument.case_id)
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .outerjoin(reading, (reading.c.version_id == DocumentVersion.id) & (reading.c.rn == 1))
        .outerjoin(
            screening, (screening.c.version_id == DocumentVersion.id) & (screening.c.rn == 1)
        )
        .outerjoin(indicators, indicators.c.run_id == screening.c.id)
        .where(CandidateDocument.removed_at.is_(None))
    )
    rows = [
        DocumentRow(
            document_id=r.document_id,
            case_id=r.case_id,
            case_reference=r.case_reference,
            candidate_name=r.candidate_name,
            case_status=r.case_status,
            document_type=r.document_type,
            document_label=_label(r.document_type),
            filename=r.original_filename,
            content_type=r.content_type,
            size_bytes=r.size_bytes,
            version_no=r.version_no,
            uploaded_at=r.uploaded_at,
            uploaded_by=r.uploaded_by_type,
            scan="DEVELOPMENT_SCANNER" if (r.scan_engine or "").startswith("dev-") else "CLEAN",
            reading_status=r.reading_status,
            reading_quality=r.reading_quality,
            screening_result=r.overall_result,
            screening_indicators=r.n or 0,
            screened_at=r.completed_at,
        )
        for r in db.execute(stmt)
    ]
    attention = [d for d in rows if d.screening_result in ATTENTION_RESULTS]
    summary = DocumentsSummary(
        total=len(rows),
        needs_attention=len(attention),
        reading_issues=sum(
            1 for d in rows if d.reading_quality in QUALITY_ISSUES or d.reading_status == "FAILED"
        ),
        not_screened=sum(1 for d in rows if d.screening_result is None),
        by_type=dict(Counter(d.document_label for d in rows).most_common()),
    )
    items = rows
    if view == "attention":
        items = attention
    elif view == "reading":
        items = [
            d for d in items if d.reading_quality in QUALITY_ISSUES or d.reading_status == "FAILED"
        ]
    elif view == "not_screened":
        items = [d for d in items if d.screening_result is None]
    if document_type:
        items = [d for d in items if d.document_type == document_type]
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            d
            for d in items
            if needle in d.case_reference.lower()
            or needle in d.candidate_name.lower()
            or needle in d.filename.lower()
        ]
    items.sort(key=lambda d: (d.screening_result in ATTENTION_RESULTS, d.uploaded_at), reverse=True)
    return DocumentsOverview(summary=summary, items=items[:LIST_LIMIT])


# --- discrepancies -------------------------------------------------------------------------------


class DiscrepancyRow(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    case_reference: str
    candidate_name: str
    case_status: str
    code: str
    title: str
    field_name: str | None
    rule_id: str
    severity: str | None
    impact: str
    recommended_action: str | None
    difference: str | None
    state: Literal["OPEN", "RESOLVED", "FOLLOW_UP"]
    resolution: str | None
    detected_at: datetime
    decided_at: datetime | None


class DiscrepanciesSummary(BaseModel):
    total: int
    open: int
    follow_up: int
    resolved: int
    by_severity: dict[str, int]
    by_title: dict[str, int]


class DiscrepanciesOverview(BaseModel):
    summary: DiscrepanciesSummary
    items: list[DiscrepancyRow]


def _assessment(d: Discrepancy) -> Assessment:
    """The stored assessment, or for findings of runs made before assessments existed, the same
    deterministic assessment computed from the finding's stored evidence (nothing is changed)."""
    if d.severity is not None:
        return Assessment(d.severity, d.recommended_action or "", d.details or {})
    refs = tuple(
        EvidenceRef(
            source=EvidenceSource(e["source"]),
            label=e.get("label", ""),
            value=e.get("value"),
            field_name=e.get("field_name"),
            document_id=e.get("document_id"),
            document_type=e.get("document_type"),
            field_id=e.get("field_id"),
            page=e.get("page"),
        )
        for e in d.evidence
    )
    finding = Finding(
        DiscrepancyCode(d.code),
        Impact(d.impact),
        SubjectType(d.subject_type),
        d.subject_id,
        d.field_name,
        d.explanation,
        refs,
        d.rule_id,
    )
    return assess(finding)


def discrepancies_overview(
    db: Session,
    *,
    q: str | None = None,
    state: str | None = None,
    severity: str | None = None,
) -> DiscrepanciesOverview:
    latest = select(
        ComparisonRun.id,
        func.row_number()
        .over(partition_by=ComparisonRun.case_id, order_by=ComparisonRun.run_no.desc())
        .label("rn"),
    ).subquery()
    stmt = (
        select(
            Discrepancy,
            BgvCase.case_reference,
            BgvCase.status,
            Candidate.full_name,
            ComparisonRun.created_at,
        )
        .join(latest, (latest.c.id == Discrepancy.run_id) & (latest.c.rn == 1))
        .join(ComparisonRun, ComparisonRun.id == Discrepancy.run_id)
        .join(BgvCase, BgvCase.id == Discrepancy.case_id)
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .where(BgvCase.status != "CANCELLED")
    )
    found = list(db.execute(stmt))
    decisions: dict[uuid.UUID, Any] = {}
    ids = [r[0].id for r in found]
    if ids:
        for res in db.execute(
            select(DiscrepancyResolution)
            .where(DiscrepancyResolution.discrepancy_id.in_(ids))
            .order_by(DiscrepancyResolution.version_no.desc())
        ).scalars():
            decisions.setdefault(res.discrepancy_id, res)
    rows: list[DiscrepancyRow] = []
    for d, ref, case_status, name, detected in found:
        dec = decisions.get(d.id)
        st = review_state(ResolutionType(dec.resolution) if dec else None)
        a = _assessment(d)
        rows.append(
            DiscrepancyRow(
                id=d.id,
                case_id=d.case_id,
                case_reference=ref,
                candidate_name=name,
                case_status=case_status,
                code=d.code,
                title=d.title,
                field_name=d.field_name,
                rule_id=d.rule_id,
                severity=a.severity,
                impact=d.impact,
                recommended_action=a.recommended_action or None,
                difference=a.details.get("difference"),
                state=st.value,
                resolution=dec.resolution if dec else None,
                detected_at=detected,
                decided_at=dec.created_at if dec else None,
            )
        )
    states = Counter(r.state for r in rows)
    summary = DiscrepanciesSummary(
        total=len(rows),
        open=states["OPEN"],
        follow_up=states["FOLLOW_UP"],
        resolved=states["RESOLVED"],
        by_severity=dict(Counter(r.severity or "NOT_ASSESSED" for r in rows)),
        by_title=dict(Counter(r.title for r in rows if r.state != "RESOLVED").most_common(8)),
    )
    items = rows
    if state:
        items = [r for r in items if r.state == state]
    if severity:
        items = [r for r in items if (r.severity or "NOT_ASSESSED") == severity]
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            r
            for r in items
            if needle in r.case_reference.lower()
            or needle in r.candidate_name.lower()
            or needle in r.title.lower()
        ]
    order = {"OPEN": 2, "FOLLOW_UP": 1, "RESOLVED": 0}
    items.sort(
        key=lambda r: (order[r.state], SEVERITY_RANK.get(r.severity or "", 0), r.detected_at),
        reverse=True,
    )
    return DiscrepanciesOverview(summary=summary, items=items[:LIST_LIMIT])
