"""Candidate portal workflow: consent, personal information, employment and education history,
information completion and final submission.

Every query is scoped to the candidate session's case (and to its tenant by RLS). Collection is
only possible while the candidate's consent is active, and the case can only be queued for
preliminary (AI-assisted) processing with active consent - checked here and enforced again by a
database trigger.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import (
    AppError,
    ConflictError,
    InvalidStateError,
    NotFoundError,
    UnprocessableError,
)
from verifyai.core.masking import mask_identifier
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import AuditAction
from verifyai.modules.candidate_portal.auth import (
    CANDIDATE_ACCESS_STATUSES,
    CandidatePrincipal,
    candidate_event,
    transition_as_candidate,
)
from verifyai.modules.candidate_portal.consent import CURRENT_NOTICE
from verifyai.modules.candidate_portal.models import (
    CandidateEducation,
    CandidateEmployment,
    CandidateProfile,
    CandidateRecordReview,
    ConsentRecord,
)
from verifyai.modules.candidate_portal.schemas import (
    CandidateOverview,
    CandidateSubmission,
    ChecklistItem,
    ConsentNoticeOut,
    ConsentOut,
    ConsentRequest,
    EducationIn,
    EducationOut,
    EmploymentIn,
    EmploymentOut,
    NoticeSectionOut,
    PortalStage,
    ProfileIn,
    ProfileOut,
    RecordOnFile,
    RecordReviewIn,
    RecordReviewOut,
)
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, CaseStatus, EvidenceType
from verifyai.modules.cases.models import BgvCase, Candidate, VerificationRequirement
from verifyai.modules.documents.models import CandidateDocument
from verifyai.modules.identity.models import Organization

MAX_HISTORY_ENTRIES = 20

# Evidence that only makes sense with at least one employment / education entry. A resume or an
# identity document alone does not require history entries (e.g. first-time job seekers).
EMPLOYMENT_EVIDENCE = frozenset(
    {
        EvidenceType.OFFER_LETTER,
        EvidenceType.EXPERIENCE_LETTER,
        EvidenceType.RELIEVING_LETTER,
        EvidenceType.PAYSLIP,
        EvidenceType.UAN_EPFO_EVIDENCE,
    }
)
EDUCATION_EVIDENCE = frozenset({EvidenceType.DEGREE_CERTIFICATE, EvidenceType.MARKSHEET})

EDITABLE_STATUSES = frozenset({CaseStatus.INFORMATION_PENDING, CaseStatus.DOCUMENTS_PENDING})


class ConsentRequiredError(AppError):
    status_code, code, title = 409, "consent_required", "Active consent is required"


def _now() -> datetime:
    return datetime.now(UTC)


# --- shared helpers --------------------------------------------------------------------------


def _case(db: Session, p: CandidatePrincipal, *, lock: bool = False) -> BgvCase:
    stmt = select(BgvCase).where(BgvCase.id == p.case_id)
    if lock:
        stmt = stmt.with_for_update()
    case = db.execute(stmt).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Case not found")
    return case


def active_consent(db: Session, case_id: uuid.UUID) -> ConsentRecord | None:
    return db.execute(
        select(ConsentRecord).where(
            ConsentRecord.case_id == case_id, ConsentRecord.state == "GIVEN"
        )
    ).scalar_one_or_none()


def ensure_ai_processing_allowed(db: Session, case_id: uuid.UUID) -> ConsentRecord:
    """Gate for any preliminary (AI-assisted) processing of a case's data.

    Raises ``ConsentRequiredError`` unless the candidate's consent is active. The database also
    refuses to move a case into AI_PROCESSING without active consent.
    """
    consent = active_consent(db, case_id)
    if consent is None:
        raise ConsentRequiredError(
            "Preliminary processing cannot start without the candidate's active consent."
        )
    return consent


def _latest_consent(db: Session, case_id: uuid.UUID) -> ConsentRecord | None:
    return db.execute(
        select(ConsentRecord)
        .where(ConsentRecord.case_id == case_id)
        .order_by(ConsentRecord.given_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def consent_out(record: ConsentRecord | None) -> ConsentOut | None:
    if record is None:
        return None
    return ConsentOut(
        state="GIVEN" if record.state == "GIVEN" else "WITHDRAWN",
        notice_version=record.notice_version,
        purpose=record.purpose,
        given_at=record.given_at,
        withdrawn_at=record.withdrawn_at,
    )


def _require_editable(db: Session, case: BgvCase) -> None:
    if active_consent(db, case.id) is None:
        raise ConsentRequiredError(
            "Give consent before providing information. You can review the notice first."
        )
    if CaseStatus(case.status) not in EDITABLE_STATUSES:
        raise InvalidStateError("Your information can no longer be changed for this case.")


def _record(
    db: Session,
    p: CandidatePrincipal,
    action: AuditAction,
    ip: str | None,
    details: dict[str, Any] | None = None,
    *,
    entity_type: str = "bgv_case",
    entity_id: uuid.UUID | None = None,
) -> None:
    audit.record(
        db, candidate_event(p, action, ip, details, entity_type=entity_type, entity_id=entity_id)
    )


def _required_types(db: Session, case_id: uuid.UUID) -> set[EvidenceType]:
    return {
        EvidenceType(t)
        for t in db.execute(
            select(VerificationRequirement.document_type).where(
                VerificationRequirement.case_id == case_id, VerificationRequirement.is_required
            )
        ).scalars()
    }


def _employments(db: Session, case_id: uuid.UUID) -> list[CandidateEmployment]:
    return list(
        db.execute(
            select(CandidateEmployment)
            .where(CandidateEmployment.case_id == case_id, CandidateEmployment.removed_at.is_(None))
            .order_by(CandidateEmployment.start_date.desc(), CandidateEmployment.created_at)
        ).scalars()
    )


def _educations(db: Session, case_id: uuid.UUID) -> list[CandidateEducation]:
    return list(
        db.execute(
            select(CandidateEducation)
            .where(CandidateEducation.case_id == case_id, CandidateEducation.removed_at.is_(None))
            .order_by(CandidateEducation.graduation_year.desc(), CandidateEducation.created_at)
        ).scalars()
    )


def _profile(db: Session, case_id: uuid.UUID) -> CandidateProfile | None:
    return db.execute(
        select(CandidateProfile).where(CandidateProfile.case_id == case_id)
    ).scalar_one_or_none()


def profile_out(profile: CandidateProfile | None) -> ProfileOut | None:
    if profile is None:
        return None
    return ProfileOut(
        full_name=profile.full_name,
        other_names=profile.other_names,
        date_of_birth=profile.date_of_birth,
        phone=profile.phone,
        address_line1=profile.address_line1,
        address_line2=profile.address_line2,
        city=profile.city,
        state=profile.state,
        postal_code=profile.postal_code,
        country=profile.country,
        uan_masked=mask_identifier(profile.uan) if profile.uan else None,
        updated_at=profile.updated_at,
    )


def employment_out(e: CandidateEmployment) -> EmploymentOut:
    return EmploymentOut.model_validate(e, from_attributes=True)


def education_out(e: CandidateEducation) -> EducationOut:
    return EducationOut.model_validate(e, from_attributes=True)


def _uploaded_counts(db: Session, case_id: uuid.UUID) -> Counter[str]:
    rows = db.execute(
        select(CandidateDocument.document_type, func.count())
        .where(CandidateDocument.case_id == case_id, CandidateDocument.removed_at.is_(None))
        .group_by(CandidateDocument.document_type)
    )
    return Counter({t: int(n) for t, n in rows})


def _missing_information(db: Session, case_id: uuid.UUID) -> list[str]:
    required = _required_types(db, case_id)
    missing: list[str] = []
    if _profile(db, case_id) is None:
        missing.append("personal_information")
    if required & EMPLOYMENT_EVIDENCE and not _employments(db, case_id):
        missing.append("employment_history")
    if required & EDUCATION_EVIDENCE and not _educations(db, case_id):
        missing.append("education_history")
    return missing


def _stage(case: BgvCase, latest: ConsentRecord | None) -> PortalStage:
    status = CaseStatus(case.status)
    if status == CaseStatus.CANCELLED:
        return "CLOSED"
    if latest is not None and latest.state == "WITHDRAWN":
        return "CONSENT_WITHDRAWN"
    if status in (CaseStatus.INVITED, CaseStatus.CONSENT_PENDING) or latest is None:
        return "CONSENT"
    if status == CaseStatus.INFORMATION_PENDING:
        return "INFORMATION"
    if status == CaseStatus.DOCUMENTS_PENDING:
        return "DOCUMENTS"
    if status == CaseStatus.CLARIFICATION_REQUIRED:
        return "CLARIFICATION"
    return "SUBMITTED"


# --- overview & consent ----------------------------------------------------------------------


def overview(db: Session, p: CandidatePrincipal, settings: Settings) -> CandidateOverview:
    case = _case(db, p)
    candidate = db.get(Candidate, case.candidate_id)
    org = db.get(Organization, case.organization_id)
    assert candidate is not None and org is not None
    latest = _latest_consent(db, case.id)
    required = _required_types(db, case.id)
    counts = _uploaded_counts(db, case.id)
    stage = _stage(case, latest)
    checklist = [
        ChecklistItem(
            document_type=t, area=area, label=label, required=t in required,
            uploaded_count=counts.get(t.value, 0),
        )
        for t, (area, label) in EVIDENCE_CATALOGUE.items()
    ]  # fmt: skip
    return CandidateOverview(
        case_reference=case.case_reference,
        organization_name=org.name,
        candidate_name=candidate.full_name,
        candidate_email=candidate.email,
        status=CaseStatus(case.status),
        stage=stage,
        can_edit=stage in ("INFORMATION", "DOCUMENTS"),
        consent=consent_out(latest),
        current_notice_version=CURRENT_NOTICE.version,
        profile_complete=_profile(db, case.id) is not None,
        employment_count=len(_employments(db, case.id)),
        education_count=len(_educations(db, case.id)),
        requires_employment=bool(required & EMPLOYMENT_EVIDENCE),
        requires_education=bool(required & EDUCATION_EVIDENCE),
        information_completed_at=case.information_completed_at,
        submitted_at=case.submitted_at,
        checklist=checklist,
        max_upload_bytes=settings.document_max_bytes,
        record_on_file=_record_on_file(db, candidate),
        record_review=_latest_review(db, case.id),
    )


def notice(db: Session, p: CandidatePrincipal) -> ConsentNoticeOut:
    org = db.get(Organization, p.organization_id)
    assert org is not None
    n = CURRENT_NOTICE
    return ConsentNoticeOut(
        version=n.version,
        purpose=n.purpose,
        purpose_label=n.purpose_label,
        title=n.title,
        organization_name=org.name,
        sections=[NoticeSectionOut(heading=s.heading, body=s.body) for s in n.sections],
        acknowledgement=n.acknowledgement,
    )


def give_consent(
    db: Session, p: CandidatePrincipal, body: ConsentRequest, ip: str | None, ua: str | None
) -> ConsentOut:
    case = _case(db, p, lock=True)
    status = CaseStatus(case.status)
    if status not in CANDIDATE_ACCESS_STATUSES - {CaseStatus.INVITED}:
        raise InvalidStateError("Consent can no longer be given for this case.")
    if body.notice_version != CURRENT_NOTICE.version or body.purpose != CURRENT_NOTICE.purpose:
        raise ConflictError("The consent notice has changed. Review the current notice and retry.")
    if active_consent(db, case.id) is not None:
        raise ConflictError("Consent has already been given.")
    record = ConsentRecord(
        organization_id=case.organization_id,
        case_id=case.id,
        candidate_id=case.candidate_id,
        notice_version=CURRENT_NOTICE.version,
        notice_sha256=CURRENT_NOTICE.sha256,
        purpose=CURRENT_NOTICE.purpose,
        state="GIVEN",
        given_at=_now(),
        ip_address=ip,
        user_agent=(ua or "")[:256] or None,
    )
    db.add(record)
    db.flush()
    _record(
        db, p, AuditAction.CONSENT_GIVEN, ip,
        {
            "notice_version": record.notice_version,
            "notice_sha256": record.notice_sha256,
            "purpose": record.purpose,
        },
        entity_type="consent_record", entity_id=record.id,
    )  # fmt: skip
    if status == CaseStatus.CONSENT_PENDING:
        transition_as_candidate(db, p, case, CaseStatus.INFORMATION_PENDING, ip)
    out = consent_out(record)
    assert out is not None
    return out


def withdraw_consent(db: Session, p: CandidatePrincipal, ip: str | None) -> ConsentOut:
    _case(db, p, lock=True)
    record = active_consent(db, p.case_id)
    if record is None:
        raise ConflictError("There is no active consent to withdraw.")
    record.state = "WITHDRAWN"
    record.withdrawn_at = _now()
    db.flush()
    _record(
        db, p, AuditAction.CONSENT_WITHDRAWN, ip,
        {"notice_version": record.notice_version, "purpose": record.purpose},
        entity_type="consent_record", entity_id=record.id,
    )  # fmt: skip
    out = consent_out(record)
    assert out is not None
    return out


# --- personal information --------------------------------------------------------------------


def get_profile(db: Session, p: CandidatePrincipal) -> ProfileOut | None:
    return profile_out(_profile(db, p.case_id))


_PROFILE_FIELDS = (
    "full_name", "other_names", "date_of_birth", "phone", "address_line1", "address_line2",
    "city", "state", "postal_code", "country",
)  # fmt: skip


def save_profile(db: Session, p: CandidatePrincipal, body: ProfileIn, ip: str | None) -> ProfileOut:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    profile = _profile(db, case.id)
    changed: list[str] = []
    if profile is None:
        profile = CandidateProfile(
            organization_id=case.organization_id, case_id=case.id, candidate_id=case.candidate_id,
            **{f: getattr(body, f) for f in _PROFILE_FIELDS}, uan=body.uan,
        )  # fmt: skip
        db.add(profile)
        changed = [*_PROFILE_FIELDS, *(["uan"] if body.uan else [])]
    else:
        for f in _PROFILE_FIELDS:
            if getattr(profile, f) != getattr(body, f):
                setattr(profile, f, getattr(body, f))
                changed.append(f)
        if "uan" in body.model_fields_set and profile.uan != body.uan:
            profile.uan = body.uan
            changed.append("uan")
    db.flush()
    if changed:
        # Field names only - values (including the UAN) are never written to the audit log.
        _record(db, p, AuditAction.CANDIDATE_PROFILE_SAVED, ip, {"fields": changed})
    out = profile_out(profile)
    assert out is not None
    return out


# --- employment / education ------------------------------------------------------------------


def list_employments(db: Session, p: CandidatePrincipal) -> list[EmploymentOut]:
    return [employment_out(e) for e in _employments(db, p.case_id)]


def _employment(
    db: Session, p: CandidatePrincipal, employment_id: uuid.UUID
) -> CandidateEmployment:
    e = db.get(CandidateEmployment, employment_id)
    if e is None or e.case_id != p.case_id or e.removed_at is not None:
        raise NotFoundError("Employment entry not found")
    return e


def add_employment(
    db: Session, p: CandidatePrincipal, body: EmploymentIn, ip: str | None
) -> EmploymentOut:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    if len(_employments(db, case.id)) >= MAX_HISTORY_ENTRIES:
        raise UnprocessableError(f"No more than {MAX_HISTORY_ENTRIES} employers can be added.")
    e = CandidateEmployment(
        organization_id=case.organization_id, case_id=case.id, **body.model_dump()
    )
    db.add(e)
    db.flush()
    _record(
        db, p, AuditAction.CANDIDATE_EMPLOYMENT_ADDED, ip,
        entity_type="candidate_employment", entity_id=e.id,
    )  # fmt: skip
    return employment_out(e)


def update_employment(
    db: Session, p: CandidatePrincipal, employment_id: uuid.UUID, body: EmploymentIn, ip: str | None
) -> EmploymentOut:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    e = _employment(db, p, employment_id)
    changed = [k for k, v in body.model_dump().items() if getattr(e, k) != v]
    for k in changed:
        setattr(e, k, getattr(body, k))
    db.flush()
    if changed:
        _record(
            db, p, AuditAction.CANDIDATE_EMPLOYMENT_UPDATED, ip, {"fields": changed},
            entity_type="candidate_employment", entity_id=e.id,
        )  # fmt: skip
    return employment_out(e)


def _linked_documents(db: Session, *, employment_id: uuid.UUID | None = None,
                      education_id: uuid.UUID | None = None) -> int:  # fmt: skip
    stmt = (
        select(func.count())
        .select_from(CandidateDocument)
        .where(CandidateDocument.removed_at.is_(None))
    )
    if employment_id is not None:
        stmt = stmt.where(CandidateDocument.employment_id == employment_id)
    if education_id is not None:
        stmt = stmt.where(CandidateDocument.education_id == education_id)
    return int(db.execute(stmt).scalar_one())


def remove_employment(
    db: Session, p: CandidatePrincipal, employment_id: uuid.UUID, ip: str | None
) -> None:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    e = _employment(db, p, employment_id)
    if _linked_documents(db, employment_id=e.id):
        raise ConflictError("Remove the documents linked to this employer first.")
    e.removed_at = _now()  # soft removal: the entry is kept for the record
    _record(
        db, p, AuditAction.CANDIDATE_EMPLOYMENT_REMOVED, ip,
        entity_type="candidate_employment", entity_id=e.id,
    )  # fmt: skip


def list_educations(db: Session, p: CandidatePrincipal) -> list[EducationOut]:
    return [education_out(e) for e in _educations(db, p.case_id)]


def _education(db: Session, p: CandidatePrincipal, education_id: uuid.UUID) -> CandidateEducation:
    e = db.get(CandidateEducation, education_id)
    if e is None or e.case_id != p.case_id or e.removed_at is not None:
        raise NotFoundError("Education entry not found")
    return e


def add_education(
    db: Session, p: CandidatePrincipal, body: EducationIn, ip: str | None
) -> EducationOut:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    if len(_educations(db, case.id)) >= MAX_HISTORY_ENTRIES:
        raise UnprocessableError(f"No more than {MAX_HISTORY_ENTRIES} qualifications can be added.")
    e = CandidateEducation(
        organization_id=case.organization_id, case_id=case.id, **body.model_dump()
    )
    db.add(e)
    db.flush()
    _record(
        db, p, AuditAction.CANDIDATE_EDUCATION_ADDED, ip,
        entity_type="candidate_education", entity_id=e.id,
    )  # fmt: skip
    return education_out(e)


def update_education(
    db: Session, p: CandidatePrincipal, education_id: uuid.UUID, body: EducationIn, ip: str | None
) -> EducationOut:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    e = _education(db, p, education_id)
    changed = [k for k, v in body.model_dump().items() if getattr(e, k) != v]
    for k in changed:
        setattr(e, k, getattr(body, k))
    db.flush()
    if changed:
        _record(
            db, p, AuditAction.CANDIDATE_EDUCATION_UPDATED, ip, {"fields": changed},
            entity_type="candidate_education", entity_id=e.id,
        )  # fmt: skip
    return education_out(e)


def remove_education(
    db: Session, p: CandidatePrincipal, education_id: uuid.UUID, ip: str | None
) -> None:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    e = _education(db, p, education_id)
    if _linked_documents(db, education_id=e.id):
        raise ConflictError("Remove the documents linked to this qualification first.")
    e.removed_at = _now()
    _record(
        db, p, AuditAction.CANDIDATE_EDUCATION_REMOVED, ip,
        entity_type="candidate_education", entity_id=e.id,
    )  # fmt: skip


# --- completion & submission -----------------------------------------------------------------


def complete_information(
    db: Session, p: CandidatePrincipal, ip: str | None, settings: Settings
) -> CandidateOverview:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    missing = _missing_information(db, case.id)
    if missing:
        raise UnprocessableError(
            "Some required information is missing.", extra={"missing": missing}
        )
    if case.status == CaseStatus.INFORMATION_PENDING.value:
        case.information_completed_at = _now()
        transition_as_candidate(db, p, case, CaseStatus.DOCUMENTS_PENDING, ip)
        _record(db, p, AuditAction.CANDIDATE_INFORMATION_COMPLETED, ip)
    db.flush()
    return overview(db, p, settings)


def submit(
    db: Session, p: CandidatePrincipal, ip: str | None, settings: Settings
) -> CandidateOverview:
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    if case.status != CaseStatus.DOCUMENTS_PENDING.value:
        raise InvalidStateError("Complete your information before submitting documents.")
    missing = _missing_information(db, case.id)
    counts = _uploaded_counts(db, case.id)
    missing += [
        f"document:{t.value}" for t in sorted(_required_types(db, case.id)) if not counts[t.value]
    ]
    if missing:
        raise UnprocessableError(
            "Some required information or documents are missing.", extra={"missing": missing}
        )
    consent = ensure_ai_processing_allowed(db, case.id)
    case.submitted_at = _now()
    # Queued for preliminary processing (no AI runs in this milestone). The database refuses this
    # transition if consent is not active.
    transition_as_candidate(db, p, case, CaseStatus.AI_PROCESSING, ip)
    _record(
        db, p, AuditAction.CANDIDATE_SUBMITTED, ip,
        {
            "documents": sum(counts.values()),
            "consent_record_id": str(consent.id),
            "notice_version": consent.notice_version,
        },
    )  # fmt: skip
    # A manually shared link is closed once the information is submitted (USED).
    from verifyai.modules.cases.invitation_links import mark_used  # avoids an import cycle

    used = mark_used(db, case.id)
    if used:
        _record(db, p, AuditAction.INVITATION_USED, ip, {"invitation_ids": [str(i) for i in used]})
    db.flush()
    return overview(db, p, settings)


# --- staff view ------------------------------------------------------------------------------


def staff_submission(db: Session, case_id: uuid.UUID) -> CandidateSubmission:
    case = db.get(BgvCase, case_id)
    if case is None:
        raise NotFoundError("Case not found")
    history = db.execute(
        select(ConsentRecord)
        .where(ConsentRecord.case_id == case_id)
        .order_by(ConsentRecord.given_at.desc())
    ).scalars()
    return CandidateSubmission(
        consent_history=[c for c in (consent_out(r) for r in history) if c is not None],
        profile=profile_out(_profile(db, case_id)),
        employments=[employment_out(e) for e in _employments(db, case_id)],
        educations=[education_out(e) for e in _educations(db, case_id)],
        information_completed_at=case.information_completed_at,
        submitted_at=case.submitted_at,
        record_review=_latest_review(db, case_id),
    )


# --- details on file ---------------------------------------------------------------------------


def _record_on_file(db: Session, candidate: Candidate) -> RecordOnFile:
    from verifyai.modules.integrations.models import ExternalCandidateMapping, Provider

    linked = db.execute(
        select(ExternalCandidateMapping.id).where(
            ExternalCandidateMapping.candidate_id == candidate.id,
            ExternalCandidateMapping.provider == Provider.ZOHO_PEOPLE.value,
        )
    ).first()
    return RecordOnFile(
        full_name=candidate.full_name,
        email=candidate.email,
        phone=candidate.phone,
        position=candidate.position,
        department=candidate.department,
        location=candidate.location,
        expected_joining_date=candidate.expected_joining_date,
        source="HR_SYSTEM" if linked else "VERIFYAI",
        source_name="Zoho People" if linked else None,
    )


def _latest_review(db: Session, case_id: uuid.UUID) -> RecordReviewOut | None:
    row = db.execute(
        select(CandidateRecordReview)
        .where(CandidateRecordReview.case_id == case_id)
        .order_by(CandidateRecordReview.created_at.desc(), CandidateRecordReview.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return RecordReviewOut(confirmed=row.confirmed, note=row.note, reviewed_at=row.created_at)


def review_record(
    db: Session, p: CandidatePrincipal, body: RecordReviewIn, ip: str | None, settings: Settings
) -> CandidateOverview:
    """The candidate confirms the details HR holds, or says what is wrong (append-only)."""
    case = _case(db, p, lock=True)
    _require_editable(db, case)
    db.add(
        CandidateRecordReview(
            organization_id=case.organization_id,
            case_id=case.id,
            candidate_id=case.candidate_id,
            confirmed=body.confirmed,
            note=None if body.confirmed else body.note,
        )
    )
    db.flush()
    # The note itself is personal data: only its length goes to the audit trail.
    _record(db, p, AuditAction.CANDIDATE_RECORD_REVIEWED, ip,
            {"confirmed": body.confirmed,
             "note_length": 0 if body.confirmed else len(body.note or "")})  # fmt: skip
    return overview(db, p, settings)
