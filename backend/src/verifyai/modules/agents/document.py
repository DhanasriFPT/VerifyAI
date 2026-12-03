"""Document Agent: what each submitted document is, what could be read from it, and what needs
a careful look. It reports on readability only - never on whether a document is authentic."""

from __future__ import annotations

from typing import Any

from verifyai.modules.agents.base import Agent, AgentContext, AgentFinding, AgentResult
from verifyai.modules.agents.domain import AgentStatus, AgentType, FindingLabel
from verifyai.modules.agents.readings import DocumentReading, FieldReading, output_value
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.discrepancies.rules import (
    LOW_CONFIDENCE_THRESHOLD,
    EvidenceRef,
    EvidenceSource,
)
from verifyai.modules.intelligence.domain import DocumentClass, DocumentQuality

# Documents issued by an employer name an employee; all others name a candidate.
_EMPLOYER_DOCUMENTS = frozenset(
    {
        DocumentClass.EXPERIENCE_LETTER.value,
        DocumentClass.RELIEVING_LETTER.value,
        DocumentClass.OFFER_LETTER.value,
        DocumentClass.PAYSLIP.value,
    }
)
_OUTPUT_NAMES = {
    "candidateName": "candidate_name",
    "employerName": "employer",
    "employeeId": "employee_id",
    "designation": "designation",
    "startDate": "start_date",
    "endDate": "end_date",
    "issueDate": "issue_date",
    "payPeriod": "pay_period",
    "university": "university",
    "institution": "college",
    "degree": "degree",
    "specialization": "specialization",
    "registrationNumber": "registration_number",
    "graduationYear": "graduation_year",
    "dateOfBirth": "date_of_birth",
    "idDocumentType": "identity_document_type",
    "maskedIdNumber": "document_number_masked",
    "maskedUan": "uan_masked",
    "establishmentName": "establishment_name",
    "visibleEmploymentPeriod": "employment_period",
    "visibleJoiningPeriod": "joining_date",
    "visibleExitPeriod": "exit_date",
}


def _output_name(name: str, document_type: str) -> str:
    if name == "candidateName" and document_type in _EMPLOYER_DOCUMENTS:
        return "employee_name"
    return _OUTPUT_NAMES.get(name, name)


def _type_label(value: str) -> str:
    try:
        return EVIDENCE_CATALOGUE[EvidenceType(value)][1]
    except ValueError:
        return "Other document"


def unreadable(d: DocumentReading) -> bool:
    return d.analysis_id is None or d.status == "FAILED" or d.quality == "UNREADABLE"


def _warning(code: str, message: str, field: str | None = None) -> dict[str, str]:
    out = {"code": code, "message": message}
    return {**out, "field": field} if field else out


def _field_warnings(f: FieldReading, name: str) -> list[dict[str, str]]:
    out = []
    if {"ungrounded_value_discarded", "value_not_in_evidence"} & set(f.flags):
        out.append(
            _warning(
                "VALUE_NOT_FOUND_IN_TEXT",
                f"A value for {f.label.lower()} was dropped because the document text does not "
                "contain it.",
                name,
            )
        )
    if f.value is None:
        return out
    if f.confidence < LOW_CONFIDENCE_THRESHOLD:
        out.append(
            _warning("LOW_CONFIDENCE", f"{f.label} was read with low confidence.", name)
        )
    if "low_source_text_confidence" in f.flags:
        out.append(_warning("UNCLEAR_TEXT", f"The text around {f.label.lower()} is unclear.", name))
    if "not_normalizable" in f.flags:
        out.append(
            _warning(
                "UNUSUAL_FORMAT", f"{f.label} could not be put into a standard format.", name
            )
        )
    return out


def _warnings(d: DocumentReading) -> list[dict[str, str]]:
    if d.analysis_id is None:
        return [_warning("NOT_READ", "This document has not been read yet.")]
    out = []
    if d.status == "FAILED":
        out.append(_warning("READING_FAILED", "This document could not be read automatically."))
    elif d.quality == DocumentQuality.UNREADABLE.value:
        out.append(_warning("UNREADABLE", "No usable text could be read from this document."))
    elif d.quality == DocumentQuality.INCOMPLETE.value:
        out.append(_warning("PAGES_MISSING", "Some pages or sections appear to be missing."))
    elif d.quality == DocumentQuality.LOW_QUALITY.value:
        out.append(_warning("LOW_QUALITY", "The text is unclear; check the values carefully."))
    if d.status == "COMPLETED_WITH_ERRORS":
        stages = ", ".join(s for s in d.failed_stages if s) or "reading"
        out.append(_warning("PARTLY_READ", f"Some steps did not finish: {stages}."))
    if not unreadable(d) and d.detected_type == DocumentClass.UNKNOWN.value:
        out.append(_warning("TYPE_UNKNOWN", "The document type could not be identified."))
    return out


def _ref(d: DocumentReading, value: str) -> EvidenceRef:
    return EvidenceRef(
        source=EvidenceSource.DOCUMENT, label=d.label, value=value, document_id=d.document_id,
        document_type=d.submitted_as.value,
    )  # fmt: skip


def _findings(d: DocumentReading) -> list[AgentFinding]:
    subject: dict[str, Any] = {"subject_type": "DOCUMENT", "subject_id": d.document_id}
    if unreadable(d):
        return [
            AgentFinding(
                check="DOCUMENT_READABILITY",
                label=FindingLabel.INSUFFICIENT_INFORMATION,
                explanation=f"The {d.label.lower()} could not be read, so nothing from it can be "
                "compared. A clearer copy may be needed.",
                evidence=(_ref(d, "Not readable"),),
                recommendation="REQUEST_MISSING_DOCUMENT",
                **subject,
            )
        ]
    out = []
    if d.quality == DocumentQuality.INCOMPLETE.value:
        out.append(
            AgentFinding(
                check="DOCUMENT_READABILITY",
                label=FindingLabel.INSUFFICIENT_INFORMATION,
                explanation=f"Some pages or sections of the {d.label.lower()} appear to be "
                "missing.",
                evidence=(_ref(d, "Pages missing"),),
                recommendation="REQUEST_MISSING_DOCUMENT",
                **subject,
            )
        )
    if d.detected_type not in (None, d.submitted_as.value, DocumentClass.UNKNOWN.value):
        detected = _type_label(d.detected_type or "")
        out.append(
            AgentFinding(
                check="DOCUMENT_TYPE",
                label=FindingLabel.DISCREPANCY,
                explanation=f"This file was submitted as {d.label.lower()}, but its content reads "
                f"like {detected.lower()}.",
                evidence=(
                    EvidenceRef(
                        source=EvidenceSource.CANDIDATE_DECLARED, label="Submitted as",
                        value=d.label, document_id=d.document_id,
                    ),
                    _ref(d, detected),
                ),
                recommendation="MANUAL_REVIEW_REQUIRED",
                confidence=d.detection_confidence,
                **subject,
            )
        )
    return out


def _document(d: DocumentReading) -> dict[str, Any]:
    known = d.detected_type not in (None, DocumentClass.UNKNOWN.value)
    document_type = d.detected_type if known and d.detected_type else d.submitted_as.value
    found = [(f, _output_name(f.name, document_type)) for f in d.fields]
    warnings = _warnings(d)
    if not unreadable(d):
        for f, name in found:
            warnings += _field_warnings(f, name)
    return {
        "document_id": d.document_id,
        "document_type": document_type,
        "type_identified": known,
        "submitted_as": d.submitted_as.value,
        "readable": not unreadable(d),
        "quality": d.quality,
        "page_count": d.page_count,
        "ocr": {
            "engine": d.ocr_engine,
            "status": d.ocr_status,
            "confidence": round(d.ocr_confidence, 3),
        },
        "type_confidence": round(d.detection_confidence, 3),
        "fields": {name: output_value(f) for f, name in found},
        "confidence": {name: round(f.confidence, 3) for f, name in found if f.value is not None},
        "review": {name: f.review_status for f, name in found},
        "warnings": warnings,
    }


class DocumentAgent(Agent):
    type = AgentType.DOCUMENT
    version = "document-agent-v1"

    def run(self, ctx: AgentContext) -> AgentResult:
        documents = [_document(d) for d in ctx.readings]
        findings = tuple(f for d in ctx.readings for f in _findings(d))
        readable = sum(1 for d in documents if d["readable"])
        total = len(documents)
        warnings = sum(len(d["warnings"]) for d in documents)
        models = sorted({d.model for d in ctx.readings if d.model})
        return AgentResult(
            AgentStatus.COMPLETED,
            f"{readable} of {total} document(s) could be read; {warnings} warning(s).",
            findings,
            {
                "documents": documents,
                "counts": {"documents": total, "readable": readable, "warnings": warnings},
            },
            model=", ".join(models)[:120] or None,
        )
