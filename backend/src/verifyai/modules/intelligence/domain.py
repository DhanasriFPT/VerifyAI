"""Document intelligence vocabulary: quality labels, document classes, field sets, review states.

Quality labels describe whether the document can be *read*. They never say anything about
whether a document is genuine; VerifyAI does not make that judgement.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from verifyai.modules.cases.domain import EvidenceType


class DocumentQuality(StrEnum):
    READABLE = "READABLE"
    LOW_QUALITY = "LOW_QUALITY"
    UNREADABLE = "UNREADABLE"
    INCOMPLETE = "INCOMPLETE"


class DocumentClass(StrEnum):
    IDENTITY_DOCUMENT = "IDENTITY_DOCUMENT"
    EXPERIENCE_LETTER = "EXPERIENCE_LETTER"
    RELIEVING_LETTER = "RELIEVING_LETTER"
    PAYSLIP = "PAYSLIP"
    OFFER_LETTER = "OFFER_LETTER"
    DEGREE_CERTIFICATE = "DEGREE_CERTIFICATE"
    MARKSHEET = "MARKSHEET"
    UAN_EPFO_EVIDENCE = "UAN_EPFO_EVIDENCE"
    RESUME = "RESUME"
    OTHER = "OTHER"  # readable, but not one of the supported types
    UNKNOWN = "UNKNOWN"  # could not be determined (e.g. no readable text)


class AnalysisStatus(StrEnum):
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"  # a stage failed; humans review everything
    FAILED = "FAILED"


class ReviewStatus(StrEnum):
    """Matches the design system's ``FieldReviewStatus``."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    EDITED = "EDITED"
    EXTRACTION_REJECTED = "EXTRACTION_REJECTED"
    UNAVAILABLE = "UNAVAILABLE"
    # Set by the system, never by a person:
    AUTO_ACCEPTED = "AUTO_ACCEPTED"  # clearly read; used, not individually checked
    AUTO_EXCLUDED = "AUTO_EXCLUDED"  # not read clearly; not used


AUTOMATIC_STATUSES = frozenset({ReviewStatus.AUTO_ACCEPTED, ReviewStatus.AUTO_EXCLUDED})


class ReviewAction(StrEnum):
    APPROVE = "APPROVE"
    EDIT = "EDIT"
    REJECT = "REJECT"
    UNAVAILABLE = "UNAVAILABLE"


ACTION_RESULT: dict[ReviewAction, ReviewStatus] = {
    ReviewAction.APPROVE: ReviewStatus.APPROVED,
    ReviewAction.EDIT: ReviewStatus.EDITED,
    ReviewAction.REJECT: ReviewStatus.EXTRACTION_REJECTED,
    ReviewAction.UNAVAILABLE: ReviewStatus.UNAVAILABLE,
}


class FieldKind(StrEnum):
    NAME = "NAME"
    ORGANIZATION = "ORGANIZATION"
    IDENTIFIER = "IDENTIFIER"
    MASKED_IDENTIFIER = "MASKED_IDENTIFIER"  # stored and shown masked only
    TEXT = "TEXT"
    DATE = "DATE"
    YEAR = "YEAR"
    PERIOD = "PERIOD"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    kind: FieldKind


def _f(name: str, label: str, kind: FieldKind) -> FieldSpec:
    return FieldSpec(name, label, kind)


_K = FieldKind
CANDIDATE_NAME = _f("candidateName", "Candidate name", _K.NAME)

EMPLOYMENT_FIELDS = (
    CANDIDATE_NAME,
    _f("employerName", "Employer", _K.ORGANIZATION),
    _f("employeeId", "Employee ID", _K.IDENTIFIER),
    _f("designation", "Designation", _K.TEXT),
    _f("startDate", "Start date", _K.DATE),
    _f("endDate", "End date", _K.DATE),
    _f("issueDate", "Issue date", _K.DATE),
)
PAYSLIP_FIELDS = (
    CANDIDATE_NAME,
    _f("employerName", "Employer", _K.ORGANIZATION),
    _f("employeeId", "Employee ID", _K.IDENTIFIER),
    _f("designation", "Designation", _K.TEXT),
    _f("payPeriod", "Pay period", _K.PERIOD),
    _f("issueDate", "Issue date", _K.DATE),
)
EDUCATION_FIELDS = (
    CANDIDATE_NAME,
    _f("university", "University", _K.ORGANIZATION),
    _f("institution", "Institution", _K.ORGANIZATION),
    _f("degree", "Degree", _K.TEXT),
    _f("specialization", "Specialization", _K.TEXT),
    _f("registrationNumber", "Registration number", _K.IDENTIFIER),
    _f("graduationYear", "Graduation year", _K.YEAR),
)
UAN_FIELDS = (
    _f("maskedUan", "UAN (masked)", _K.MASKED_IDENTIFIER),
    _f("establishmentName", "Establishment name", _K.ORGANIZATION),
    _f("visibleEmploymentPeriod", "Employment period shown", _K.PERIOD),
    _f("visibleJoiningPeriod", "Joining date shown", _K.DATE),
    _f("visibleExitPeriod", "Exit date shown", _K.DATE),
)
IDENTITY_FIELDS = (
    CANDIDATE_NAME,
    _f("dateOfBirth", "Date of birth", _K.DATE),
    _f("idDocumentType", "Identity document type", _K.TEXT),
    _f("maskedIdNumber", "Document number (masked)", _K.MASKED_IDENTIFIER),
)
# A resume is free-form: the most recent employment and the first education entry, when
# clearly structured (see mock_handlers). Comparison rules use only the name for now.
RESUME_FIELDS = (
    CANDIDATE_NAME,
    _f("dateOfBirth", "Date of birth", _K.DATE),
    _f("employerName", "Employer", _K.ORGANIZATION),
    _f("designation", "Designation", _K.TEXT),
    _f("startDate", "Start date", _K.DATE),
    _f("endDate", "End date", _K.DATE),
    _f("degree", "Degree", _K.TEXT),
    _f("university", "University", _K.ORGANIZATION),
    _f("institution", "Institution", _K.ORGANIZATION),
    _f("graduationYear", "Graduation year", _K.YEAR),
)

FIELD_SETS: dict[DocumentClass, tuple[FieldSpec, ...]] = {
    DocumentClass.EXPERIENCE_LETTER: EMPLOYMENT_FIELDS,
    DocumentClass.RELIEVING_LETTER: EMPLOYMENT_FIELDS,
    DocumentClass.OFFER_LETTER: EMPLOYMENT_FIELDS,
    DocumentClass.PAYSLIP: PAYSLIP_FIELDS,
    DocumentClass.DEGREE_CERTIFICATE: EDUCATION_FIELDS,
    DocumentClass.MARKSHEET: EDUCATION_FIELDS,
    DocumentClass.UAN_EPFO_EVIDENCE: UAN_FIELDS,
    DocumentClass.IDENTITY_DOCUMENT: IDENTITY_FIELDS,
    DocumentClass.RESUME: RESUME_FIELDS,
    DocumentClass.OTHER: (),
    DocumentClass.UNKNOWN: (),
}

# Classes that correspond directly to a candidate checklist type.
EVIDENCE_TO_CLASS: dict[EvidenceType, DocumentClass] = {
    e: DocumentClass(e.value) for e in EvidenceType
}

FIELD_SPECS: dict[str, FieldSpec] = {
    spec.name: spec for specs in FIELD_SETS.values() for spec in specs
}
