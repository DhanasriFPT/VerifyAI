"""Candidate document collection and staff access.

Upload pipeline: state/consent check -> validation (size, extension, MIME, signature, structure)
-> SHA-256 -> duplicate check -> malware scan -> encrypted write-once storage -> immutable version
row -> audit. Rejections are audited with a reason code (never file contents). Staff listing and
downloads are audited as access events.
"""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import AppError, ConflictError, NotFoundError, UnprocessableError
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.auth import CandidatePrincipal, candidate_event
from verifyai.modules.candidate_portal.models import CandidateEducation, CandidateEmployment
from verifyai.modules.candidate_portal.schemas import (
    DocumentFields,
    DocumentOut,
    DocumentVersionOut,
)
from verifyai.modules.candidate_portal.service import (
    EDUCATION_EVIDENCE,
    ConsentRequiredError,
    active_consent,
)
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, CaseStatus, EvidenceArea, EvidenceType
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.documents.scanning import (
    MalwareScanner,
    ScannerUnavailableError,
    ScanVerdict,
)
from verifyai.modules.documents.storage import (
    ENCRYPTION_SCHEME,
    DocumentStorage,
    StorageIntegrityError,
    storage_key_for,
)
from verifyai.modules.documents.validation import (
    UploadRejectedError,
    ValidatedFile,
    validate_upload,
)
from verifyai.modules.identity.service import Principal


def _now() -> datetime:
    return datetime.now(UTC)


class UploadRejected(AppError):  # noqa: N818 - rendered as a problem response
    code, title = "upload_rejected", "The file was not accepted"

    def __init__(self, reason: str, message: str, status_code: int = 422) -> None:
        super().__init__(message, extra={"reason": reason})
        self.status_code = status_code


class ScannerUnavailable(AppError):  # noqa: N818
    status_code, code, title = 503, "scanner_unavailable", "File scanning is unavailable"


class StoredFileIntegrityError(AppError):
    status_code, code, title = 500, "integrity_check_failed", "Stored file integrity check failed"


@dataclass(frozen=True)
class IncomingFile:
    filename: str | None
    declared_type: str | None
    data: bytes


@dataclass(frozen=True)
class DocumentContent:
    data: bytes
    filename: str
    content_type: str
    sha256: str


# --- presentation ----------------------------------------------------------------------------


def _version_out(v: DocumentVersion) -> DocumentVersionOut:
    return DocumentVersionOut.model_validate(v, from_attributes=True)


def _documents_out(db: Session, case_id: uuid.UUID, *, include_removed: bool) -> list[DocumentOut]:
    stmt = select(CandidateDocument).where(CandidateDocument.case_id == case_id)
    if not include_removed:
        stmt = stmt.where(CandidateDocument.removed_at.is_(None))
    docs = list(db.execute(stmt.order_by(CandidateDocument.created_at)).scalars())
    versions: dict[uuid.UUID, list[DocumentVersion]] = defaultdict(list)
    if docs:
        for v in db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id.in_([d.id for d in docs]))
            .order_by(DocumentVersion.version_no.desc())
        ).scalars():
            versions[v.document_id].append(v)
    out = []
    for d in docs:
        vs = versions.get(d.id)
        if not vs:
            continue  # a document row without a stored version is never exposed
        etype = EvidenceType(d.document_type)
        area, label = EVIDENCE_CATALOGUE[etype]
        out.append(
            DocumentOut(
                id=d.id, document_type=etype, area=area, label=label,
                employment_id=d.employment_id, education_id=d.education_id,
                created_at=d.created_at, removed_at=d.removed_at,
                current_version=_version_out(vs[0]), versions=[_version_out(v) for v in vs],
            )
        )  # fmt: skip
    return out


# --- candidate actions -----------------------------------------------------------------------


def _locked_case(db: Session, p: CandidatePrincipal) -> BgvCase:
    case = db.execute(
        select(BgvCase).where(BgvCase.id == p.case_id).with_for_update()
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Case not found")
    return case


def _require_upload_allowed(
    db: Session, case: BgvCase, allowed: CaseStatus = CaseStatus.DOCUMENTS_PENDING
) -> None:
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError("Give consent before uploading documents.")
    if case.status != allowed.value:
        if allowed == CaseStatus.CLARIFICATION_REQUIRED:
            raise ConflictError(
                "Additional documents can only be added while clarification is open."
            )
        raise ConflictError(
            "Documents can be uploaded after your information is complete and before you submit."
        )


def candidate_documents(db: Session, p: CandidatePrincipal) -> list[DocumentOut]:
    return _documents_out(db, p.case_id, include_removed=False)


def _reject(
    db: Session,
    p: CandidatePrincipal,
    ip: str | None,
    reason: str,
    message: str,
    status_code: int,
    details: dict[str, Any],
) -> UploadRejected:
    audit.record(
        db,
        candidate_event(
            p, AuditAction.DOCUMENT_UPLOAD_REJECTED, ip, {"reason": reason, **details},
            outcome=AuditOutcome.FAILURE,
        ),
    )  # fmt: skip
    db.commit()  # keep the rejection audit even though the request fails
    return UploadRejected(reason, message, status_code)


def _check_and_scan(
    db: Session,
    p: CandidatePrincipal,
    incoming: IncomingFile,
    ip: str | None,
    settings: Settings,
    scanner: MalwareScanner,
    document_type: str,
) -> tuple[ValidatedFile, str]:
    base = {"document_type": document_type, "size_bytes": len(incoming.data)}
    try:
        checked = validate_upload(
            incoming.filename,
            incoming.declared_type,
            incoming.data,
            settings.document_max_bytes,
            max_pages=settings.document_max_pages,
        )
    except UploadRejectedError as exc:
        raise _reject(db, p, ip, exc.code, exc.message, exc.status_code, base) from exc

    duplicate = db.execute(
        select(CandidateDocument.document_type)
        .join(DocumentVersion, DocumentVersion.document_id == CandidateDocument.id)
        .where(
            CandidateDocument.case_id == p.case_id,
            CandidateDocument.removed_at.is_(None),
            DocumentVersion.sha256 == checked.sha256,
        )
        .limit(1)
    ).scalar_one_or_none()
    if duplicate is not None:
        label = EVIDENCE_CATALOGUE[EvidenceType(duplicate)][1].lower()
        raise _reject(
            db, p, ip, "duplicate_file",
            f"This exact file has already been uploaded (as {label}).", 409,
            {**base, "sha256": checked.sha256},
        )  # fmt: skip

    try:
        result = scanner.scan(incoming.data)
    except ScannerUnavailableError as exc:
        raise ScannerUnavailable("Files cannot be checked right now. Try again later.") from exc
    if result.verdict != ScanVerdict.CLEAN:
        raise _reject(
            db, p, ip, "malware_detected",
            "This file was flagged by our security scan and was not stored.", 422,
            {**base, "sha256": checked.sha256, "scan_engine": result.engine,
             "signature": result.signature},
        )  # fmt: skip
    return checked, result.engine


def _store_version(
    db: Session,
    p: CandidatePrincipal,
    doc: CandidateDocument,
    version_no: int,
    incoming: IncomingFile,
    checked: ValidatedFile,
    engine: str,
    storage: DocumentStorage,
) -> DocumentVersion:
    version_id = uuid.uuid4()
    key = storage_key_for(p.organization_id, p.case_id, version_id)
    storage.put(key, incoming.data)
    version = DocumentVersion(
        id=version_id,
        organization_id=p.organization_id,
        case_id=p.case_id,
        document_id=doc.id,
        version_no=version_no,
        original_filename=checked.display_name,
        content_type=checked.content_type,
        size_bytes=checked.size_bytes,
        sha256=checked.sha256,
        storage_key=key,
        encryption=ENCRYPTION_SCHEME,
        encryption_key_id=storage.key_id,
        scan_status=ScanVerdict.CLEAN.value,
        scan_engine=engine,
        scanned_at=_now(),
        uploaded_by_type=ActorType.CANDIDATE.value,
        uploaded_by_id=p.candidate_id,
    )
    db.add(version)
    db.flush()
    return version


def _validate_link(db: Session, p: CandidatePrincipal, fields: DocumentFields) -> None:
    area = EVIDENCE_CATALOGUE[fields.document_type][0]
    if fields.employment_id is not None:
        if area not in (EvidenceArea.EMPLOYMENT, EvidenceArea.UAN):
            raise UnprocessableError("Only employment documents can be linked to an employer.")
        e = db.get(CandidateEmployment, fields.employment_id)
        if e is None or e.case_id != p.case_id or e.removed_at is not None:
            raise UnprocessableError("Employer not found", extra={"field": "employment_id"})
    if fields.education_id is not None:
        if fields.document_type not in EDUCATION_EVIDENCE:
            raise UnprocessableError("Only education documents can be linked to a qualification.")
        e2 = db.get(CandidateEducation, fields.education_id)
        if e2 is None or e2.case_id != p.case_id or e2.removed_at is not None:
            raise UnprocessableError("Qualification not found", extra={"field": "education_id"})


def upload_document(
    db: Session,
    p: CandidatePrincipal,
    fields: DocumentFields,
    incoming: IncomingFile,
    ip: str | None,
    settings: Settings,
    scanner: MalwareScanner,
    storage: DocumentStorage,
    *,
    allowed_status: CaseStatus = CaseStatus.DOCUMENTS_PENDING,
) -> DocumentOut:
    """``allowed_status`` is CLARIFICATION_REQUIRED for additional evidence (see discrepancies)."""
    case = _locked_case(db, p)
    _require_upload_allowed(db, case, allowed_status)
    _validate_link(db, p, fields)
    active = db.execute(
        select(func.count())
        .select_from(CandidateDocument)
        .where(CandidateDocument.case_id == case.id, CandidateDocument.removed_at.is_(None))
    ).scalar_one()
    if active >= settings.documents_per_case_limit:
        raise UnprocessableError(
            f"No more than {settings.documents_per_case_limit} documents can be uploaded."
        )
    checked, engine = _check_and_scan(
        db, p, incoming, ip, settings, scanner, fields.document_type.value
    )
    doc = CandidateDocument(
        organization_id=case.organization_id,
        case_id=case.id,
        document_type=fields.document_type.value,
        employment_id=fields.employment_id,
        education_id=fields.education_id,
    )
    db.add(doc)
    db.flush()
    version = _store_version(db, p, doc, 1, incoming, checked, engine, storage)
    audit.record(
        db,
        candidate_event(
            p, AuditAction.DOCUMENT_UPLOADED, ip,
            {
                "document_type": doc.document_type, "version_no": 1,
                "version_id": str(version.id), "sha256": version.sha256,
                "size_bytes": version.size_bytes, "content_type": version.content_type,
                "scan_engine": engine,
            },
            entity_type="candidate_document", entity_id=doc.id,
        ),
    )  # fmt: skip
    return _one(db, p.case_id, doc.id)


def add_version(
    db: Session,
    p: CandidatePrincipal,
    document_id: uuid.UUID,
    incoming: IncomingFile,
    ip: str | None,
    settings: Settings,
    scanner: MalwareScanner,
    storage: DocumentStorage,
) -> DocumentOut:
    case = _locked_case(db, p)
    _require_upload_allowed(db, case)
    doc = _candidate_doc(db, p, document_id)
    latest = db.execute(
        select(func.max(DocumentVersion.version_no)).where(DocumentVersion.document_id == doc.id)
    ).scalar_one()
    count = int(latest or 0)
    if count >= settings.versions_per_document_limit:
        raise UnprocessableError(
            f"No more than {settings.versions_per_document_limit} versions can be uploaded."
        )
    checked, engine = _check_and_scan(db, p, incoming, ip, settings, scanner, doc.document_type)
    version = _store_version(db, p, doc, count + 1, incoming, checked, engine, storage)
    audit.record(
        db,
        candidate_event(
            p, AuditAction.DOCUMENT_VERSION_ADDED, ip,
            {
                "document_type": doc.document_type, "version_no": version.version_no,
                "version_id": str(version.id), "sha256": version.sha256,
                "size_bytes": version.size_bytes, "content_type": version.content_type,
                "scan_engine": engine,
            },
            entity_type="candidate_document", entity_id=doc.id,
        ),
    )  # fmt: skip
    return _one(db, p.case_id, doc.id)


def _candidate_doc(db: Session, p: CandidatePrincipal, document_id: uuid.UUID) -> CandidateDocument:
    doc = db.get(CandidateDocument, document_id)
    if doc is None or doc.case_id != p.case_id or doc.removed_at is not None:
        raise NotFoundError("Document not found")
    return doc


def _one(db: Session, case_id: uuid.UUID, document_id: uuid.UUID) -> DocumentOut:
    for d in _documents_out(db, case_id, include_removed=True):
        if d.id == document_id:
            return d
    raise NotFoundError("Document not found")


def remove_document(
    db: Session, p: CandidatePrincipal, document_id: uuid.UUID, ip: str | None
) -> None:
    case = _locked_case(db, p)
    _require_upload_allowed(db, case)
    doc = _candidate_doc(db, p, document_id)
    doc.removed_at = _now()  # the stored file and its versions are preserved
    audit.record(
        db,
        candidate_event(
            p, AuditAction.DOCUMENT_REMOVED, ip, {"document_type": doc.document_type},
            entity_type="candidate_document", entity_id=doc.id,
        ),
    )  # fmt: skip


# --- staff access ----------------------------------------------------------------------------


def staff_event(
    actor: Principal,
    action: AuditAction,
    case_id: uuid.UUID,
    ip: str | None,
    details: dict[str, Any] | None = None,
    *,
    entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None,
    outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> AuditEvent:
    return AuditEvent(
        action=action,
        outcome=outcome,
        actor_type=ActorType.USER,
        organization_id=actor.organization_id,
        actor_id=actor.user_id,
        entity_type=entity_type,
        entity_id=str(entity_id or case_id),
        case_id=case_id,
        ip_address=ip,
        details=details,
    )


def staff_documents(
    db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None
) -> list[DocumentOut]:
    if db.get(BgvCase, case_id) is None:  # other tenants' cases are invisible under RLS
        raise NotFoundError("Case not found")
    docs = _documents_out(db, case_id, include_removed=True)
    audit.record(
        db, staff_event(actor, AuditAction.DOCUMENT_LIST_VIEWED, case_id, ip, {"count": len(docs)})
    )
    return docs


def staff_download(
    db: Session,
    actor: Principal,
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    ip: str | None,
    storage: DocumentStorage,
) -> DocumentContent:
    version = db.get(DocumentVersion, version_id)
    if version is None or version.case_id != case_id or version.document_id != document_id:
        raise NotFoundError("Document not found")
    details = {"version_no": version.version_no, "version_id": str(version.id)}
    try:
        data = storage.get(version.storage_key)
        ok = hashlib.sha256(data).hexdigest() == version.sha256
    except (StorageIntegrityError, FileNotFoundError):
        ok = False
    if not ok:
        audit.record(
            db,
            staff_event(
                actor, AuditAction.DOCUMENT_DOWNLOADED, case_id, ip,
                {**details, "error": "integrity_check_failed"},
                entity_type="candidate_document", entity_id=document_id,
                outcome=AuditOutcome.FAILURE,
            ),
        )  # fmt: skip
        db.commit()
        raise StoredFileIntegrityError(
            "The stored file failed its integrity check. It was not served."
        )
    audit.record(
        db,
        staff_event(
            actor, AuditAction.DOCUMENT_DOWNLOADED, case_id, ip, details,
            entity_type="candidate_document", entity_id=document_id,
        ),
    )  # fmt: skip
    return DocumentContent(
        data=data,
        filename=version.original_filename,
        content_type=version.content_type,
        sha256=version.sha256,
    )
