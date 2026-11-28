"""Runs the screening providers for a document version and stores a new, immutable run.

Called by the processing pipeline after a document is read, by a reviewer ("Run screening
again") and by the development backfill command. Each call creates run_no + 1; earlier runs are
never changed. Runs under the case's tenant context (row-level security).
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField
from verifyai.modules.screening.domain import (
    CONFIG_VERSION,
    CheckResult,
    CheckStatus,
    DocumentAnalysisProvider,
    Duplicate,
    RunStatus,
    RunTrigger,
    ScreeningInput,
    ScreeningResult,
    now,
    overall_result,
)
from verifyai.modules.screening.models import (
    DocumentScreeningArtifact,
    DocumentScreeningFinding,
    DocumentScreeningRun,
)
from verifyai.modules.screening.providers import default_providers
from verifyai.modules.templates.service import active_refs


def _label(document_type: str) -> str:
    try:
        return EVIDENCE_CATALOGUE[EvidenceType(document_type)][1]
    except ValueError:
        return document_type


def latest_version(db: Session, document_id: uuid.UUID) -> DocumentVersion | None:
    return db.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def _ocr(db: Session, version_id: uuid.UUID) -> tuple[dict[str, Any] | None, str | None]:
    a = db.execute(
        select(DocumentAnalysis)
        .where(DocumentAnalysis.version_id == version_id)
        .order_by(DocumentAnalysis.run_no.desc())
        .limit(1)
    ).scalar_one_or_none()
    if a is None:
        return None, None
    issue = db.execute(
        select(ExtractedField).where(
            ExtractedField.analysis_id == a.id, ExtractedField.field_name == "issueDate"
        )
    ).scalar_one_or_none()
    issue_date = None
    if issue is not None:
        issue_date = issue.reviewed_normalized_value or issue.normalized_value
    return {
        "status": a.status,
        "quality": a.quality,
        "ocr_engine": a.ocr_engine,
        "ocr_status": a.ocr_status,
        "ocr_confidence": round(a.ocr_confidence, 3),
        "ocr_language": a.ocr_language,
        "page_count": a.page_count,
    }, issue_date


def _fields(db: Session, version_id: uuid.UUID) -> dict[str, str]:
    """Extracted values of the latest reading of this version (a reviewer's correction wins)."""
    a = db.execute(
        select(DocumentAnalysis.id)
        .where(DocumentAnalysis.version_id == version_id)
        .order_by(DocumentAnalysis.run_no.desc())
        .limit(1)
    ).scalar_one_or_none()
    if a is None:
        return {}
    out: dict[str, str] = {}
    for f in db.execute(select(ExtractedField).where(ExtractedField.analysis_id == a)).scalars():
        value = f.reviewed_value or f.value
        if value and f.field_name not in out:
            out[f.field_name] = value
    return out


def _duplicates(
    db: Session, doc: CandidateDocument, version: DocumentVersion
) -> tuple[Duplicate, ...]:
    rows = db.execute(
        select(
            CandidateDocument.id,
            CandidateDocument.document_type,
            BgvCase.id,
            BgvCase.case_reference,
        )
        .join(DocumentVersion, DocumentVersion.document_id == CandidateDocument.id)
        .join(BgvCase, BgvCase.id == CandidateDocument.case_id)
        .where(
            DocumentVersion.sha256 == version.sha256,
            CandidateDocument.id != doc.id,
            CandidateDocument.removed_at.is_(None),
        )
        .distinct()
    ).all()
    return tuple(
        Duplicate(str(did), str(cid), ref, _label(dtype), cid == doc.case_id)
        for did, dtype, cid, ref in rows
    )


def _next_run_no(db: Session, version_id: uuid.UUID) -> int:
    current = db.execute(
        select(func.max(DocumentScreeningRun.run_no)).where(
            DocumentScreeningRun.version_id == version_id
        )
    ).scalar()
    return int(current or 0) + 1


def screen_version(
    db: Session,
    data: bytes | None,
    doc: CandidateDocument,
    version: DocumentVersion,
    trigger: RunTrigger,
    *,
    max_pages: int = 50,
    requested_by: uuid.UUID | None = None,
    providers: list[DocumentAnalysisProvider] | None = None,
    storage: Any = None,
    trust_store_dir: str | None = None,
    forensics_max_pages: int = 3,
) -> DocumentScreeningRun:
    """Screen one stored version. ``data`` None means the stored file could not be read."""
    started = now()
    checks: list[CheckResult]
    if data is None:
        checks = [
            CheckResult(
                "storage",
                "VerifyAI storage",
                "1",
                CheckStatus.FAILED,
                "STORAGE_UNREADABLE",
                "The stored file could not be read, so no check could run.",
            )
        ]
    else:
        ocr, issue_date = _ocr(db, version.id)
        inp = ScreeningInput(
            data=data,
            content_type=version.content_type,
            filename=version.original_filename,
            document_type=doc.document_type,
            stored_sha256=version.sha256,
            size_bytes=version.size_bytes,
            scan_status=version.scan_status,
            scan_engine=version.scan_engine,
            scanned_at=version.scanned_at,
            duplicates=_duplicates(db, doc, version),
            ocr=ocr,
            issue_date=issue_date,
            max_pages=max_pages,
            fields=_fields(db, version.id),
            templates=active_refs(db, storage, doc.document_type),
        )
        chosen = providers or default_providers(trust_store_dir, forensics_max_pages)
        checks = [p.safe_run(inp) for p in chosen]
    result = overall_result(checks) if data is not None else ScreeningResult.ANALYSIS_NOT_AVAILABLE
    failed = [c for c in checks if c.status == CheckStatus.FAILED]
    status = (
        RunStatus.FAILED
        if len(failed) == len(checks)
        else RunStatus.COMPLETED_WITH_ERRORS
        if failed
        else RunStatus.COMPLETED
    )
    run = DocumentScreeningRun(
        id=uuid.uuid4(),
        organization_id=doc.organization_id,
        case_id=doc.case_id,
        document_id=doc.id,
        version_id=version.id,
        run_no=_next_run_no(db, version.id),
        trigger=trigger.value,
        status=status.value,
        overall_result=result.value,
        config_version=CONFIG_VERSION,
        checks=[c.as_json() for c in checks],
        started_at=started,
        completed_at=now(),
        requested_by=requested_by,
    )
    db.add(run)
    db.flush()
    position = 0
    for c in checks:
        for f in c.findings:
            db.add(
                DocumentScreeningFinding(
                    organization_id=doc.organization_id,
                    case_id=doc.case_id,
                    run_id=run.id,
                    document_id=doc.id,
                    position=position,
                    provider=c.provider,
                    code=f.code,
                    severity=f.severity.value,
                    title=f.title[:200],
                    explanation=f.explanation,
                    recommended_action=f.recommended_action,
                    method=f.method[:200],
                    limitations=f.limitations,
                    evidence=f.evidence,
                    page=f.page,
                    region=f.region,
                    tool=c.tool[:64],
                    tool_version=c.tool_version[:64],
                )
            )
            position += 1
    db.flush()
    artifacts = _store_artifacts(db, storage, doc, run, checks)
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.DOCUMENT_SCREENED,
            outcome=AuditOutcome.SUCCESS if status != RunStatus.FAILED else AuditOutcome.FAILURE,
            actor_type=ActorType.SYSTEM,
            organization_id=doc.organization_id,
            entity_type="candidate_document",
            entity_id=str(doc.id),
            case_id=doc.case_id,
            details={
                "run_id": str(run.id),
                "run_no": run.run_no,
                "version_id": str(version.id),
                "trigger": trigger.value,
                "result": result.value,
                "status": status.value,
                "findings": position,
                "artifacts": artifacts,
                "config_version": CONFIG_VERSION,
                "checks": {c.provider: c.result_code for c in checks},
            },
        ),
    )
    return run


def _store_artifacts(
    db: Session,
    storage: Any,
    doc: CandidateDocument,
    run: DocumentScreeningRun,
    checks: list[CheckResult],
) -> int:
    """Encrypt and store generated visuals; without storage they are not kept (counted 0)."""
    if storage is None:
        return 0
    stored = 0
    for c in checks:
        for a in c.artifacts:
            artifact_id = uuid.uuid4()
            key = f"{doc.organization_id.hex}/{doc.case_id.hex}/screening-{artifact_id.hex}.bin"
            storage.put(key, a.data)
            db.add(
                DocumentScreeningArtifact(
                    id=artifact_id,
                    organization_id=doc.organization_id,
                    case_id=doc.case_id,
                    run_id=run.id,
                    document_id=doc.id,
                    provider=c.provider,
                    name=a.name[:64],
                    kind=a.kind,
                    page=a.page,
                    content_type=a.content_type,
                    storage_key=key,
                    sha256=hashlib.sha256(a.data).hexdigest(),
                    size_bytes=len(a.data),
                )
            )
            stored += 1
    db.flush()
    return stored


def screening_options(settings: Any) -> dict[str, Any]:
    """Screening settings from the application settings (trust store, forensic page limit)."""
    return {
        "max_pages": settings.document_max_pages,
        "trust_store_dir": settings.signature_trust_store_dir,
        "forensics_max_pages": settings.forensics_max_pages,
    }


def read_and_screen(
    db: Session, storage: Any, doc: CandidateDocument, trigger: RunTrigger, **kwargs: Any
) -> DocumentScreeningRun | None:
    """Screen the document's current version, reading it from encrypted storage."""
    version = latest_version(db, doc.id)
    if version is None:
        return None
    try:
        data: bytes | None = storage.get(version.storage_key)
    except Exception:
        data = None  # recorded as STORAGE_UNREADABLE; a changed file is caught by FileHashProvider
    return screen_version(db, data, doc, version, trigger, storage=storage, **kwargs)
