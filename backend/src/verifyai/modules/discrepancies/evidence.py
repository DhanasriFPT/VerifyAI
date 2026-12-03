"""Builds the comparison input snapshot (``CaseEvidence``) for one case from the database.

Only human-reviewed document values are used (the AI agents may also ask for the values that are
still waiting for review, to show early results):

* APPROVED -> the original AI value (``from_ai=True``)
* AUTO_ACCEPTED -> the original AI value, accepted by the system (marked as such)
* EDITED   -> the analyst's corrected value (``from_ai=False``)
* EXTRACTION_REJECTED / UNAVAILABLE / AUTO_EXCLUDED / PENDING -> no value

Identifiers are masked before they enter the snapshot. The UAN declared by the candidate is
reduced to its last four digits.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.masking import mask_identifier, mask_identifiers
from verifyai.modules.candidate_portal.models import (
    CandidateEducation,
    CandidateEmployment,
    CandidateProfile,
)
from verifyai.modules.cases.domain import EvidenceType
from verifyai.modules.cases.models import VerificationRequirement
from verifyai.modules.discrepancies.review_models import ClarificationAttachment
from verifyai.modules.discrepancies.rules import (
    CaseEvidence,
    DeclaredEducation,
    DeclaredEmployment,
    DeclaredProfile,
    DocEvidence,
    DocField,
)
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.intelligence.domain import AUTOMATIC_STATUSES, ReviewStatus
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField


def _mask(v: str | None) -> str | None:
    return mask_identifiers(v) if v else v


def effective_field(f: ExtractedField, *, include_pending: bool = False) -> DocField:
    status = ReviewStatus(f.review_status)
    if status in (ReviewStatus.APPROVED, ReviewStatus.AUTO_ACCEPTED) or (
        include_pending and status == ReviewStatus.PENDING
    ):
        value, from_ai = f.value, True
    elif status == ReviewStatus.EDITED:
        value, from_ai = f.reviewed_value, False
    else:
        value, from_ai = None, True
    return DocField(
        field_id=str(f.id), name=f.field_name, value=_mask(value), review_status=status.value,
        confidence=f.confidence, from_ai=from_ai, page=f.page,
        evidence_text=_mask(f.evidence_text),
    )  # fmt: skip


def pending_value_count(db: Session, case_id: uuid.UUID) -> int:
    """Extracted values (on current document versions) that still need a human decision."""
    return sum(
        1
        for _, _, a in _current_analyses(db, case_id)
        for f in _fields(db, a)
        if f.review_status == ReviewStatus.PENDING.value and f.value is not None
    )


def _current_analyses(
    db: Session, case_id: uuid.UUID
) -> list[tuple[CandidateDocument, DocumentVersion, DocumentAnalysis | None]]:
    out = []
    # Additional evidence sent in answer to a clarification is reviewed by people; it is not
    # part of the automated comparison.
    clarification_docs = select(ClarificationAttachment.document_id).where(
        ClarificationAttachment.case_id == case_id
    )
    docs = db.execute(
        select(CandidateDocument)
        .where(
            CandidateDocument.case_id == case_id,
            CandidateDocument.removed_at.is_(None),
            CandidateDocument.id.not_in(clarification_docs),
        )
        .order_by(CandidateDocument.created_at, CandidateDocument.id)
    ).scalars()
    for doc in docs:
        version = db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        if version is None:
            continue
        analysis = db.execute(
            select(DocumentAnalysis)
            .where(DocumentAnalysis.version_id == version.id)
            .order_by(DocumentAnalysis.run_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        out.append((doc, version, analysis))
    return out


def unchecked_fields(db: Session, case_id: uuid.UUID) -> list[ExtractedField]:
    """Values (of current document versions) that the system accepted or left out."""
    return [
        f
        for _, _, a in _current_analyses(db, case_id)
        for f in _fields(db, a)
        if ReviewStatus(f.review_status) in AUTOMATIC_STATUSES
    ]


def _fields(db: Session, analysis: DocumentAnalysis | None) -> list[ExtractedField]:
    if analysis is None:
        return []
    return list(
        db.execute(
            select(ExtractedField)
            .where(ExtractedField.analysis_id == analysis.id)
            .order_by(ExtractedField.field_name)
        ).scalars()
    )


def load_case_evidence(
    db: Session, case_id: uuid.UUID, today: date, *, include_pending: bool = False
) -> CaseEvidence:
    profile = db.execute(
        select(CandidateProfile).where(CandidateProfile.case_id == case_id)
    ).scalar_one_or_none()
    employments = db.execute(
        select(CandidateEmployment).where(
            CandidateEmployment.case_id == case_id, CandidateEmployment.removed_at.is_(None)
        )
    ).scalars()
    educations = db.execute(
        select(CandidateEducation).where(
            CandidateEducation.case_id == case_id, CandidateEducation.removed_at.is_(None)
        )
    ).scalars()
    required = db.execute(
        select(VerificationRequirement.document_type).where(
            VerificationRequirement.case_id == case_id,
            VerificationRequirement.is_required.is_(True),
        )
    ).scalars()
    documents = []
    for doc, version, a in _current_analyses(db, case_id):
        documents.append(
            DocEvidence(
                document_id=str(doc.id), document_type=EvidenceType(doc.document_type),
                filename=version.original_filename,
                employment_id=str(doc.employment_id) if doc.employment_id else None,
                education_id=str(doc.education_id) if doc.education_id else None,
                analysis_status=a.status if a else None, quality=a.quality if a else None,
                classified_type=a.classified_type if a else None,
                fields={
                    f.field_name: effective_field(f, include_pending=include_pending)
                    for f in _fields(db, a)
                },
            )
        )  # fmt: skip
    return CaseEvidence(
        today=today,
        profile=DeclaredProfile(
            id=str(profile.id), full_name=profile.full_name, other_names=profile.other_names,
            date_of_birth=profile.date_of_birth,
            uan_masked=mask_identifier(profile.uan) if profile.uan else None,
        ) if profile else None,
        employments=tuple(
            DeclaredEmployment(
                id=str(e.id), employer_name=e.employer_name, designation=e.designation,
                start_date=e.start_date, end_date=e.end_date, employee_id=e.employee_id,
            )
            for e in employments
        ),
        educations=tuple(
            DeclaredEducation(
                id=str(e.id), institution=e.institution, degree=e.degree,
                graduation_year=e.graduation_year, university=e.university,
                specialization=e.specialization,
            )
            for e in educations
        ),
        documents=tuple(documents),
        required_types=frozenset(EvidenceType(t) for t in required),
    )  # fmt: skip


def digest(evidence: CaseEvidence) -> str:
    """SHA-256 of the canonical snapshot (proves which inputs a stored run was computed from)."""

    def conv(o: Any) -> Any:
        if hasattr(o, "__dataclass_fields__"):
            return {k: conv(getattr(o, k)) for k in o.__dataclass_fields__}
        if isinstance(o, dict):
            return {str(k): conv(v) for k, v in sorted(o.items())}
        if isinstance(o, (tuple, list)):
            return [conv(x) for x in o]
        if isinstance(o, frozenset):
            return sorted(conv(x) for x in o)
        if isinstance(o, date):
            return o.isoformat()
        return o

    payload = json.dumps(conv(evidence), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()
