"""Case processing: run document analysis for a submitted case, then hand it to human review.

Runs as the SYSTEM actor in the case's tenant context. AI output never decides the case status:
whatever the analysis finds, the case moves to EXTRACTION_REVIEW for a person to check.

Consent is checked before processing starts and again before each document. If it is no longer
active, nothing is analysed (work already done in this run is discarded) and the case returns to
DOCUMENTS_PENDING so the candidate can decide again.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from verifyai.db.session import set_tenant_context
from verifyai.modules.agents.orchestrator import Registry
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.service import active_consent
from verifyai.modules.cases.domain import CaseStatus, EvidenceType, check_transition
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.documents.storage import DocumentStorage, StorageIntegrityError
from verifyai.modules.intelligence.analysis import AnalysisResult, DocumentAnalyzer
from verifyai.modules.intelligence.domain import AnalysisStatus, DocumentClass, DocumentQuality
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField, OcrPageRecord

logger = logging.getLogger("verifyai.processing")


@dataclass(frozen=True)
class ProcessingDeps:
    sessionmaker: sessionmaker[Session]
    analyzer: DocumentAnalyzer
    storage: DocumentStorage
    # Screening settings (trust store, page limits); None = the process settings.
    screening: dict[str, Any] | None = None
    # The AI agents to run after a case is processed (None: not automatically).
    agents: Registry | None = None
    # Also accept values, compare and draft the report (needs ``agents``).
    draft_report: bool = False


class _ConsentWithdrawnError(Exception):
    pass


def _event(
    org: uuid.UUID, case_id: uuid.UUID, action: AuditAction, details: dict[str, Any],
    *, actor: ActorType = ActorType.SYSTEM, entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None, outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> AuditEvent:  # fmt: skip
    return AuditEvent(
        action=action, outcome=outcome, actor_type=actor, organization_id=org,
        entity_type=entity_type, entity_id=str(entity_id or case_id), case_id=case_id,
        details=details,
    )  # fmt: skip


def _transition(db: Session, case: BgvCase, target: CaseStatus, reason: str) -> None:
    source = CaseStatus(case.status)
    check_transition(source, target, ActorType.SYSTEM.value)
    case.status = target.value
    case.status_changed_at = datetime.now(UTC)
    audit.record(
        db,
        _event(case.organization_id, case.id, AuditAction.CASE_STATUS_CHANGED,
               {"from": source.value, "to": target.value, "reason": reason}),
    )  # fmt: skip


def _pending_versions(
    db: Session, case_id: uuid.UUID
) -> list[tuple[CandidateDocument, DocumentVersion]]:
    docs = db.execute(
        select(CandidateDocument)
        .where(CandidateDocument.case_id == case_id, CandidateDocument.removed_at.is_(None))
        .order_by(CandidateDocument.created_at)
    ).scalars()
    out = []
    for doc in docs:
        version = db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        if version is None:
            continue
        done = db.execute(
            select(DocumentAnalysis.id).where(DocumentAnalysis.version_id == version.id).limit(1)
        ).first()
        if done is None:
            out.append((doc, version))
    return out


def _failed(doc: CandidateDocument, version: DocumentVersion, error: str) -> DocumentAnalysis:
    return DocumentAnalysis(
        organization_id=doc.organization_id, case_id=doc.case_id, document_id=doc.id,
        version_id=version.id, status=AnalysisStatus.FAILED.value,
        declared_type=doc.document_type, quality=DocumentQuality.UNREADABLE.value,
        quality_confidence=0.0, quality_reasons=[],
        quality_summary="The document could not be analysed automatically.",
        classified_type=DocumentClass.UNKNOWN.value, classification_confidence=0.0,
        classification_rationale="Not classified because analysis failed.", extraction_type=None,
        ocr_engine="none", ocr_status="FAILED", ocr_language="und", ocr_confidence=0.0,
        page_count=0, provider="none", model_id="none", prompt_versions={}, input_digests={},
        raw_ai_output={}, errors=[{"stage": "pipeline", "error": error}],
    )  # fmt: skip


def _persist(
    db: Session, doc: CandidateDocument, version: DocumentVersion, r: AnalysisResult
) -> DocumentAnalysis:
    analysis = DocumentAnalysis(
        organization_id=doc.organization_id, case_id=doc.case_id, document_id=doc.id,
        version_id=version.id, status=r.status.value, declared_type=doc.document_type,
        quality=r.quality.value, quality_confidence=r.quality_confidence,
        quality_reasons=r.quality_reasons, quality_summary=r.quality_summary,
        classified_type=r.classified_type.value,
        classification_confidence=r.classification_confidence,
        classification_rationale=r.classification_rationale,
        extraction_type=r.extraction_type.value if r.extraction_type else None,
        ocr_engine=r.ocr.engine, ocr_status=r.ocr.status.value, ocr_language=r.ocr.language,
        ocr_confidence=r.ocr.confidence, page_count=len(r.ocr.pages), provider=r.provider,
        model_id=r.model_id, prompt_versions=r.prompt_versions, input_digests=r.input_digests,
        raw_ai_output=r.raw_outputs, errors=r.errors,
    )  # fmt: skip
    db.add(analysis)
    db.flush()
    for page in r.ocr.pages:
        db.add(
            OcrPageRecord(
                organization_id=doc.organization_id, analysis_id=analysis.id,
                page_no=page.page_no, text=page.text, language=page.language,
                confidence=page.confidence, width=page.width, height=page.height,
                lines=[
                    {"text": ln.text, "confidence": ln.confidence,
                     "bbox": ln.bbox.as_dict() if ln.bbox else None}
                    for ln in page.lines
                ],
            )
        )  # fmt: skip
    for f in r.fields:
        db.add(
            ExtractedField(
                organization_id=doc.organization_id, case_id=doc.case_id,
                analysis_id=analysis.id, document_id=doc.id, field_name=f.name,
                field_kind=f.kind.value, value=f.value, normalized_value=f.normalized_value,
                confidence=f.confidence, page=f.page, evidence_text=f.evidence_text,
                bounding_box=f.bounding_box, model_version=f.model_version, flags=f.flags,
            )
        )  # fmt: skip
    db.flush()
    return analysis


def _screen(
    db: Session,
    deps: ProcessingDeps,
    data: bytes | None,
    doc: CandidateDocument,
    version: DocumentVersion,
) -> None:
    """Local document screening after reading. A screening error never fails the analysis."""
    from verifyai.core.config import get_settings
    from verifyai.modules.screening.domain import RunTrigger
    from verifyai.modules.screening.service import screen_version, screening_options

    try:
        with db.begin_nested():
            screen_version(
                db,
                data,
                doc,
                version,
                RunTrigger.PROCESSING,
                storage=deps.storage,
                **(deps.screening or screening_options(get_settings())),
            )
    except Exception:
        logger.exception("document_screening_failed")


def _analyze_case(deps: ProcessingDeps, db: Session, case: BgvCase) -> dict[str, int]:
    summary = {"documents": 0, "failed": 0, "fields": 0, "fields_found": 0}
    for doc, version in _pending_versions(db, case.id):
        if active_consent(db, case.id) is None:
            raise _ConsentWithdrawnError
        summary["documents"] += 1
        try:
            data = deps.storage.get(version.storage_key)
            if hashlib.sha256(data).hexdigest() != version.sha256:
                raise StorageIntegrityError("hash mismatch")
            result = deps.analyzer.analyze(
                data, version.content_type, EvidenceType(doc.document_type)
            )
            analysis = _persist(db, doc, version, result)
            _screen(db, deps, data, doc, version)
            found = sum(1 for f in result.fields if f.value is not None)
            details: dict[str, Any] = {
                "version_id": str(version.id), "status": result.status.value,
                "quality": result.quality.value, "classified_type": result.classified_type.value,
                "declared_type": doc.document_type,
                "extraction_type": result.extraction_type.value if result.extraction_type else None,
                "fields_total": len(result.fields), "fields_found": found,
                "provider": result.provider, "model_id": result.model_id,
                "prompt_versions": result.prompt_versions, "errors": result.errors,
            }  # fmt: skip
            summary["fields"] += len(result.fields)
            summary["fields_found"] += found
        except (StorageIntegrityError, FileNotFoundError) as exc:
            analysis = _failed(doc, version, "stored_file_unreadable")
            db.add(analysis)
            db.flush()
            _screen(db, deps, None, doc, version)
            details = {
                "version_id": str(version.id),
                "status": "FAILED",
                "error": type(exc).__name__,
            }
            summary["failed"] += 1
        except Exception as exc:
            logger.exception("document_analysis_failed")
            analysis = _failed(doc, version, type(exc).__name__)
            db.add(analysis)
            db.flush()
            details = {
                "version_id": str(version.id),
                "status": "FAILED",
                "error": type(exc).__name__,
            }
            summary["failed"] += 1
        audit.record(
            db,
            _event(case.organization_id, case.id, AuditAction.DOCUMENT_ANALYZED, details,
                   actor=ActorType.AI, entity_type="candidate_document", entity_id=doc.id),
        )  # fmt: skip
    return summary


def _run_agents(deps: ProcessingDeps, db: Session, org_id: uuid.UUID, case_id: uuid.UUID) -> None:
    """After the processing is saved, so that nothing here can undo it."""
    from verifyai.modules.agents.service import run_automatic
    from verifyai.modules.discrepancies.automatic import process

    if not deps.agents:
        return
    try:
        set_tenant_context(db, org_id, None)
        if deps.draft_report:
            process(db, case_id, deps.agents)
        else:
            run_automatic(db, case_id, deps.agents)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.error("automatic_analysis_failed", extra={"error": type(exc).__name__})


def process_case(deps: ProcessingDeps, org_id: uuid.UUID, case_id: uuid.UUID) -> str:
    """Process one queued case. Returns "processed", "blocked_no_consent", "skipped" or "failed"."""
    with deps.sessionmaker() as db:
        set_tenant_context(db, org_id, None)
        case = db.execute(
            select(BgvCase).where(BgvCase.id == case_id).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if case is None or case.status != CaseStatus.AI_PROCESSING.value:
            return "skipped"
        try:
            if active_consent(db, case.id) is None:
                raise _ConsentWithdrawnError
            summary = _analyze_case(deps, db, case)
            _transition(db, case, CaseStatus.EXTRACTION_REVIEW, "documents_analysed")
            audit.record(
                db, _event(org_id, case.id, AuditAction.PROCESSING_COMPLETED, dict(summary))
            )
            db.commit()
            _run_agents(deps, db, org_id, case_id)
            return "processed"
        except _ConsentWithdrawnError:
            db.rollback()
            set_tenant_context(db, org_id, None)
            case = db.execute(
                select(BgvCase).where(BgvCase.id == case_id).with_for_update()
            ).scalar_one()
            if case.status == CaseStatus.AI_PROCESSING.value:
                _transition(db, case, CaseStatus.DOCUMENTS_PENDING, "consent_not_active")
                audit.record(
                    db,
                    _event(org_id, case.id, AuditAction.PROCESSING_BLOCKED_NO_CONSENT,
                           {"reason": "consent_not_active"}, outcome=AuditOutcome.DENIED),
                )  # fmt: skip
            db.commit()
            return "blocked_no_consent"
        except Exception as exc:
            logger.exception("case_processing_failed")
            db.rollback()
            set_tenant_context(db, org_id, None)
            audit.record(
                db,
                _event(org_id, case_id, AuditAction.PROCESSING_FAILED,
                       {"error": type(exc).__name__}, outcome=AuditOutcome.FAILURE),
            )  # fmt: skip
            db.commit()
            return "failed"


def run_pending(deps: ProcessingDeps, limit: int = 50) -> dict[str, int]:
    """Process every queued case (worker / CLI entry point)."""
    with deps.sessionmaker() as db:
        rows = list(db.execute(text("SELECT * FROM pending_processing_cases(:n)"), {"n": limit}))
    counts: dict[str, int] = {}
    for row in rows:
        outcome = process_case(deps, row.organization_id, row.case_id)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts
