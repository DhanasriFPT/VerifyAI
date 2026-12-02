"""Deterministic assessment of each comparison finding (cross-document rules).

Adds, in application code only, what a reviewer needs next to a finding: a severity, a
recommended action, the candidate-declared and document values with their normalised forms,
the difference between them, and the source document, page and region. No language model is
involved and no value is invented: everything comes from the finding's own evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from verifyai.modules.discrepancies.normalization import (
    PartialDate,
    basic,
    compare_dates,
    compare_designation,
    compare_identifier,
    compare_name,
    compare_org,
    compare_year,
)
from verifyai.modules.discrepancies.rules import DiscrepancyCode as C
from verifyai.modules.discrepancies.rules import EvidenceSource, Finding

ASSESSMENT_VERSION = "cross-doc-assessment-v1"


class Action:
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"
    REQUEST_CLARIFICATION = "REQUEST_CLARIFICATION"
    REQUEST_MISSING_DOCUMENT = "REQUEST_MISSING_DOCUMENT"
    CHECK_EXTRACTED_VALUE = "CHECK_EXTRACTED_VALUE"


ACTIONS = (
    Action.MANUAL_REVIEW_REQUIRED,
    Action.REQUEST_CLARIFICATION,
    Action.REQUEST_MISSING_DOCUMENT,
    Action.CHECK_EXTRACTED_VALUE,
)

# Severity of each rule's finding. Never a verdict: MEDIUM means "a person must look at this".
POLICY: dict[C, tuple[str, str]] = {
    C.NAME_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.NAME_VARIATION: ("LOW", Action.MANUAL_REVIEW_REQUIRED),
    C.EMPLOYER_NAME_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.EMPLOYEE_ID_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.DESIGNATION_MISMATCH: ("LOW", Action.MANUAL_REVIEW_REQUIRED),
    C.EMPLOYMENT_START_DATE_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.EMPLOYMENT_END_DATE_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.EMPLOYMENT_GAP: ("LOW", Action.REQUEST_CLARIFICATION),
    C.EMPLOYMENT_OVERLAP: ("LOW", Action.REQUEST_CLARIFICATION),
    C.INSTITUTION_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.DEGREE_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.SPECIALIZATION_MISMATCH: ("LOW", Action.MANUAL_REVIEW_REQUIRED),
    C.GRADUATION_YEAR_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.UAN_EMPLOYER_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.UAN_PERIOD_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.CROSS_DOCUMENT_MISMATCH: ("MEDIUM", Action.MANUAL_REVIEW_REQUIRED),
    C.MISSING_DOCUMENT: ("LOW", Action.REQUEST_MISSING_DOCUMENT),
    C.MISSING_FIELD: ("LOW", Action.CHECK_EXTRACTED_VALUE),
    C.LOW_EXTRACTION_CONFIDENCE: ("LOW", Action.CHECK_EXTRACTED_VALUE),
}

DATE_FIELDS = ("startDate", "endDate", "issueDate", "dateOfBirth")
_COMPARE = {
    "candidateName": compare_name,
    "employerName": compare_org,
    "institution": compare_org,
    "university": compare_org,
    "employeeId": compare_identifier,
    "registrationNumber": compare_identifier,
    "designation": compare_designation,
}


@dataclass(frozen=True)
class Assessment:
    severity: str
    recommended_action: str
    details: dict[str, Any]


def _days(a: str | None, b: str | None) -> int | None:
    pa, pb = PartialDate.parse(a), PartialDate.parse(b)
    if pa is None or pb is None or pa.day is None or pb.day is None:
        return None
    return (pb.first_day() - pa.first_day()).days


def _difference(
    field: str | None, left: str | None, right: str | None
) -> tuple[str | None, str | None, str | None]:
    """(normalised left, normalised right, plain-language difference)."""
    if left is None or right is None:
        return (basic(left) or None, basic(right) or None, None)
    if field in DATE_FIELDS:
        c = compare_dates(left, right)
        days = _days(left, right)
        if days is not None and days != 0:
            later = "later" if days > 0 else "earlier"
            return c.left, c.right, f"The document date is {abs(days)} day(s) {later}."
        return c.left, c.right, None if c.matched else "The dates differ."
    if field == "graduationYear":
        c = compare_year(left, right)
        if c.left and c.right and c.left != c.right:
            delta = int(c.right) - int(c.left)
            return c.left, c.right, f"The document year differs by {abs(delta)} year(s)."
        return c.left, c.right, None
    fn = _COMPARE.get(field or "")
    if fn is not None:
        c = fn(left, right)
        return c.left, c.right, None if c.matched else "The values differ after normalisation."
    lv, rv = basic(left), basic(right)
    return lv or None, rv or None, None if lv == rv else "The values differ."


def assess(f: Finding, regions: dict[str, Any] | None = None) -> Assessment:
    """Severity, recommended action and comparison details for one finding.

    ``regions`` maps extracted-field ids to their bounding boxes (when the reading recorded
    one)."""
    severity, action = POLICY.get(f.code, ("LOW", Action.MANUAL_REVIEW_REQUIRED))
    declared = next((e for e in f.evidence if e.source == EvidenceSource.CANDIDATE_DECLARED), None)
    docs = [e for e in f.evidence if e.source == EvidenceSource.DOCUMENT]
    sources = [
        {
            "document_id": e.document_id,
            "document_type": e.document_type,
            "label": e.label,
            "field_id": e.field_id,
            "page": e.page,
            "region": (regions or {}).get(e.field_id or ""),
        }
        for e in docs
    ]
    details: dict[str, Any] = {"assessment_version": ASSESSMENT_VERSION, "sources": sources}
    left_ref = declared or (docs[0] if len(docs) > 1 else None)
    right_ref = (docs[1] if declared is None and len(docs) > 1 else docs[0]) if docs else None
    if (
        left_ref is not None
        and right_ref is not None
        and f.code
        not in (
            C.MISSING_DOCUMENT,
            C.MISSING_FIELD,
            C.LOW_EXTRACTION_CONFIDENCE,
        )
    ):
        field = f.field_name or right_ref.field_name
        nl, nr, diff = _difference(field, left_ref.value, right_ref.value)
        details.update(
            {
                "compared": "DECLARED_VS_DOCUMENT" if declared else "DOCUMENT_VS_DOCUMENT",
                "left": {"label": left_ref.label, "value": left_ref.value, "normalized": nl},
                "right": {"label": right_ref.label, "value": right_ref.value, "normalized": nr},
                "result": "MISMATCH",
                "difference": diff,
            }
        )
    return Assessment(severity, action, details)
