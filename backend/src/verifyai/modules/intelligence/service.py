"""Staff access to document intelligence results and human review of extracted fields.

Reading results requires ``documents:read``. Recording a review decision requires
``reviews:manage`` and that the reviewer is an administrator or the case's assigned analyst, and
is only possible while the case is in EXTRACTION_REVIEW. Every decision is appended to
``field_reviews`` with the original AI value, the corrected value, reviewer, reason and time.
Field values are never written to the audit log.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.errors import (
    ConflictError,
    InvalidStateError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableError,
)
from verifyai.core.masking import mask_identifiers
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, CaseStatus, EvidenceType
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission, RoleCode
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.domain import (
    ACTION_RESULT,
    AUTOMATIC_STATUSES,
    FIELD_SPECS,
    FieldKind,
    ReviewAction,
    ReviewStatus,
)
from verifyai.modules.intelligence.models import (
    DocumentAnalysis,
    ExtractedField,
    FieldReview,
    OcrPageRecord,
)
from verifyai.modules.intelligence.normalize import normalize, normalize_masked
from verifyai.modules.intelligence.schemas import (
    AnalysedDocument,
    AnalysisOut,
    CaseIntelligence,
    DocumentAnalysisDetail,
    DocumentIntelligenceSummary,
    ExtractedFieldOut,
    FieldReviewOut,
    OcrLineOut,
    OcrPageOut,
    ReviewRequest,
)

MIN_REASON = 5


def _event(
    actor: Principal, action: AuditAction, case_id: uuid.UUID, ip: str | None,
    details: dict[str, Any] | None = None, *, entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None, outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> AuditEvent:  # fmt: skip
    return AuditEvent(
        action=action, outcome=outcome, actor_type=ActorType.USER,
        organization_id=actor.organization_id, actor_id=actor.user_id, entity_type=entity_type,
        entity_id=str(entity_id or case_id), case_id=case_id, ip_address=ip, details=details,
    )  # fmt: skip


def _case(db: Session, case_id: uuid.UUID, *, lock: bool = False) -> BgvCase:
    stmt = select(BgvCase).where(BgvCase.id == case_id)
    if lock:
        stmt = stmt.with_for_update()
    case = db.execute(stmt).scalar_one_or_none()  # other tenants' cases are invisible (RLS)
    if case is None:
        raise NotFoundError("Case not found")
    return case


def can_review(actor: Principal, case: BgvCase) -> bool:
    if Permission.REVIEWS_MANAGE not in actor.permissions:
        return False
    return RoleCode.ADMIN.value in actor.roles or actor.user_id == case.assigned_analyst_id


def _fields_open(db: Session, case: BgvCase) -> bool:
    """Values can be reviewed in extraction review, and corrected after the system accepted them
    (until the first decision on a finding)."""
    if case.status == CaseStatus.EXTRACTION_REVIEW.value:
        return True
    if case.status != CaseStatus.PRELIMINARY_REVIEW.value:
        return False
    from verifyai.modules.discrepancies.automatic import was_automatic

    return was_automatic(db, case.id)


def _current_version(db: Session, doc_id: uuid.UUID) -> DocumentVersion | None:
    return db.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == doc_id)
        .order_by(DocumentVersion.version_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def _analysis_for(db: Session, version_id: uuid.UUID) -> DocumentAnalysis | None:
    return db.execute(
        select(DocumentAnalysis)
        .where(DocumentAnalysis.version_id == version_id)
        .order_by(DocumentAnalysis.run_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def _mismatch(a: DocumentAnalysis) -> bool:
    return a.classified_type not in (a.declared_type, "UNKNOWN")


# --- queries ---------------------------------------------------------------------------------


def case_intelligence(db: Session, actor: Principal, case_id: uuid.UUID) -> CaseIntelligence:
    case = _case(db, case_id)
    docs = db.execute(
        select(CandidateDocument)
        .where(CandidateDocument.case_id == case_id, CandidateDocument.removed_at.is_(None))
        .order_by(CandidateDocument.created_at)
    ).scalars()
    items = []
    for doc in docs:
        version = _current_version(db, doc.id)
        if version is None:
            continue
        a = _analysis_for(db, version.id)
        fields = (
            list(
                db.execute(
                    select(ExtractedField).where(ExtractedField.analysis_id == a.id)
                ).scalars()
            )
            if a
            else []
        )
        etype = EvidenceType(doc.document_type)
        items.append(
            DocumentIntelligenceSummary(
                document_id=doc.id, document_type=etype, label=EVIDENCE_CATALOGUE[etype][1],
                original_filename=version.original_filename, version_no=version.version_no,
                analysis_id=a.id if a else None, analysis_status=a.status if a else None,
                quality=a.quality if a else None,
                classified_type=a.classified_type if a else None,
                classification_confidence=a.classification_confidence if a else None,
                type_mismatch=_mismatch(a) if a else False,
                fields_total=len(fields),
                fields_found=sum(1 for f in fields if f.value is not None),
                fields_reviewed=sum(
                    1 for f in fields
                    if f.review_status != ReviewStatus.PENDING
                    and f.review_status not in AUTOMATIC_STATUSES
                ),
            )
        )  # fmt: skip
    return CaseIntelligence(
        case_status=CaseStatus(case.status), can_review=can_review(actor, case), documents=items
    )


def _field_out(
    f: ExtractedField, history: list[FieldReview], names: dict[uuid.UUID, str]
) -> ExtractedFieldOut:
    spec = FIELD_SPECS.get(f.field_name)
    return ExtractedFieldOut(
        id=f.id, document_id=f.document_id, field_name=f.field_name,
        label=spec.label if spec else f.field_name, kind=f.field_kind, value=f.value,
        normalized_value=f.normalized_value, confidence=f.confidence, page=f.page,
        evidence_text=f.evidence_text, bounding_box=f.bounding_box,
        model_version=f.model_version, flags=f.flags,
        review_status=ReviewStatus(f.review_status), reviewed_value=f.reviewed_value,
        reviewed_normalized_value=f.reviewed_normalized_value,
        reviewed_by_name=names.get(f.reviewed_by) if f.reviewed_by else None,
        reviewed_at=f.reviewed_at, version=f.version,
        history=[
            FieldReviewOut(
                id=h.id, action=ReviewAction(h.action), from_status=ReviewStatus(h.from_status),
                to_status=ReviewStatus(h.to_status), original_ai_value=h.original_ai_value,
                previous_value=h.previous_value, corrected_value=h.corrected_value,
                reason=h.reason, reviewer_id=h.reviewer_id,
                reviewer_name=names.get(h.reviewer_id), created_at=h.created_at,
            )
            for h in history
        ],
    )  # fmt: skip


def _fields_out(db: Session, fields: list[ExtractedField]) -> list[ExtractedFieldOut]:
    history: dict[uuid.UUID, list[FieldReview]] = defaultdict(list)
    if fields:
        for h in db.execute(
            select(FieldReview)
            .where(FieldReview.field_id.in_([f.id for f in fields]))
            .order_by(FieldReview.created_at.desc())
        ).scalars():
            history[h.field_id].append(h)
    user_ids = {f.reviewed_by for f in fields if f.reviewed_by} | {
        h.reviewer_id for hs in history.values() for h in hs
    }
    names = (
        {
            row.id: row.full_name
            for row in db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
        }
        if user_ids
        else {}
    )
    return [_field_out(f, history[f.id], names) for f in fields]


def document_analysis(
    db: Session, actor: Principal, case_id: uuid.UUID, document_id: uuid.UUID, ip: str | None
) -> DocumentAnalysisDetail:
    case = _case(db, case_id)
    doc = db.get(CandidateDocument, document_id)
    if doc is None or doc.case_id != case_id:
        raise NotFoundError("Document not found")
    version = _current_version(db, doc.id)
    if version is None:
        raise NotFoundError("Document not found")
    a = _analysis_for(db, version.id)
    pages: list[OcrPageOut] = []
    fields: list[ExtractedField] = []
    if a is not None:
        for p in db.execute(
            select(OcrPageRecord)
            .where(OcrPageRecord.analysis_id == a.id)
            .order_by(OcrPageRecord.page_no)
        ).scalars():
            # Identifiers are masked in every API response; the stored text is unchanged.
            pages.append(
                OcrPageOut(
                    page_no=p.page_no, text=mask_identifiers(p.text), language=p.language,
                    confidence=p.confidence, width=p.width, height=p.height,
                    lines=[
                        OcrLineOut(text=mask_identifiers(ln["text"]), confidence=ln["confidence"],
                                   bbox=ln.get("bbox"))
                        for ln in p.lines
                    ],
                )
            )  # fmt: skip
        fields = list(
            db.execute(
                select(ExtractedField)
                .where(ExtractedField.analysis_id == a.id)
                .order_by(ExtractedField.created_at, ExtractedField.field_name)
            ).scalars()
        )
    etype = EvidenceType(doc.document_type)
    audit.record(
        db,
        _event(actor, AuditAction.ANALYSIS_VIEWED, case_id, ip,
               {"analysis_id": str(a.id) if a else None},
               entity_type="candidate_document", entity_id=doc.id),
    )  # fmt: skip
    return DocumentAnalysisDetail(
        case_status=CaseStatus(case.status),
        can_review=can_review(actor, case) and _fields_open(db, case),
        document=AnalysedDocument(
            id=doc.id, document_type=etype, label=EVIDENCE_CATALOGUE[etype][1],
            version_id=version.id, version_no=version.version_no,
            original_filename=version.original_filename, content_type=version.content_type,
            size_bytes=version.size_bytes,
        ),
        analysis=AnalysisOut(
            id=a.id, status=a.status, declared_type=EvidenceType(a.declared_type),
            quality=a.quality, quality_confidence=a.quality_confidence,
            quality_reasons=a.quality_reasons, quality_summary=a.quality_summary,
            classified_type=a.classified_type,
            classification_confidence=a.classification_confidence,
            classification_rationale=a.classification_rationale, type_mismatch=_mismatch(a),
            extraction_type=a.extraction_type,
            ocr_engine=a.ocr_engine, ocr_status=a.ocr_status, ocr_language=a.ocr_language,
            ocr_confidence=a.ocr_confidence, page_count=a.page_count, provider=a.provider,
            model_id=a.model_id, prompt_versions=a.prompt_versions, errors=a.errors,
            created_at=a.created_at,
        )
        if a
        else None,
        pages=pages,
        fields=_fields_out(db, fields),
    )  # fmt: skip


# --- review ----------------------------------------------------------------------------------


def _deny(db: Session, actor: Principal, case: BgvCase, ip: str | None, rule: str) -> None:
    audit.record(
        db,
        _event(actor, AuditAction.PERMISSION_DENIED, case.id, ip,
               {"attempted": "review_field", "rule": rule}, outcome=AuditOutcome.DENIED),
    )  # fmt: skip
    db.commit()  # keep the denial audit although the request fails
    raise PermissionDeniedError(
        "Only the case's assigned analyst or an administrator can review extracted fields"
    )


def review_field(
    db: Session,
    actor: Principal,
    case_id: uuid.UUID,
    field_id: uuid.UUID,
    body: ReviewRequest,
    ip: str | None,
) -> ExtractedFieldOut:
    case = _case(db, case_id, lock=True)
    if not can_review(actor, case):
        _deny(db, actor, case, ip, "assigned_analyst_or_admin")
    if not _fields_open(db, case):
        raise InvalidStateError("Extracted fields can only be reviewed during extraction review.")
    field = db.execute(
        select(ExtractedField).where(ExtractedField.id == field_id).with_for_update()
    ).scalar_one_or_none()
    if field is None or field.case_id != case_id:
        raise NotFoundError("Field not found")
    if field.version != body.expected_version:
        raise ConflictError("This field was changed by someone else. Reload and try again.")

    action = body.action
    reason = body.reason
    if action != ReviewAction.APPROVE and (reason is None or len(reason) < MIN_REASON):
        raise UnprocessableError(
            f"Give a reason of at least {MIN_REASON} characters.", extra={"field": "reason"}
        )
    kind = FieldKind(field.field_kind)
    new_value: str | None = None
    new_normalized: str | None = None
    if action == ReviewAction.APPROVE:
        if field.value is None:
            raise UnprocessableError(
                "There is no extracted value to approve. Use Edit or Unavailable instead."
            )
        new_value, new_normalized = field.value, field.normalized_value
    elif action == ReviewAction.EDIT:
        if not body.value:
            raise UnprocessableError("Enter the corrected value.", extra={"field": "value"})
        # Identifiers are kept masked even when typed in full by the reviewer.
        new_value = (
            normalize_masked(body.value)
            if kind == FieldKind.MASKED_IDENTIFIER
            else mask_identifiers(body.value)
        )
        if new_value is None:
            raise UnprocessableError("Enter a valid value.", extra={"field": "value"})
        if new_value == field.value:
            raise UnprocessableError(
                "The corrected value matches the extracted value. Use Approve instead.",
                extra={"field": "value"},
            )
        new_normalized = normalize(kind, new_value)

    previous = field.reviewed_value if field.review_status != ReviewStatus.PENDING else field.value
    from_status = ReviewStatus(field.review_status)
    to_status = ACTION_RESULT[action]
    now = datetime.now(UTC)
    db.add(
        FieldReview(
            organization_id=case.organization_id, case_id=case.id, field_id=field.id,
            action=action.value, from_status=from_status.value, to_status=to_status.value,
            original_ai_value=field.value, previous_value=previous, corrected_value=new_value,
            corrected_normalized_value=new_normalized, reason=reason, reviewer_id=actor.user_id,
        )
    )  # fmt: skip
    field.review_status = to_status.value
    field.reviewed_value = new_value
    field.reviewed_normalized_value = new_normalized
    field.reviewed_by = actor.user_id
    field.reviewed_at = now
    db.flush()
    audit.record(
        db,
        _event(actor, AuditAction.FIELD_REVIEWED, case.id, ip,
               {"field_name": field.field_name, "document_id": str(field.document_id),
                "action": action.value, "from": from_status.value, "to": to_status.value,
                "version": field.version},
               entity_type="extracted_field", entity_id=field.id),
    )  # fmt: skip
    return _fields_out(db, [field])[0]


def request_processing(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None) -> str:
    case = _case(db, case_id)
    if not can_review(actor, case):
        _deny(db, actor, case, ip, "assigned_analyst_or_admin")
    if case.status != CaseStatus.AI_PROCESSING.value:
        raise InvalidStateError("Only cases waiting for processing can be processed.")
    audit.record(db, _event(actor, AuditAction.PROCESSING_REQUESTED, case.id, ip))
    return "queued"
