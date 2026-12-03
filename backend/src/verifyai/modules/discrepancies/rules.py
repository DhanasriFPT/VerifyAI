"""Deterministic preliminary comparison rules (no AI, no database).

Input: a snapshot of what the candidate declared and the *human-reviewed* values extracted from
their documents (``CaseEvidence``). Output: findings (discrepancies), an evidence matrix and one
of the three preliminary outcomes. The same input always gives the same output.

Every finding references at least one piece of evidence (a declared value, a document field or
a case requirement); ``Finding`` refuses to exist without one, and the database enforces it too.

Outcome precedence: INCOMPLETE > REVIEW_REQUIRED > NO_MISMATCH_DETECTED. Findings never say a
document is genuine or not, and never accuse the candidate: they describe what differs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType, PreliminaryOutcome
from verifyai.modules.discrepancies.normalization import (
    Comparison,
    MatchLevel,
    PartialDate,
    compare_dates,
    compare_degree,
    compare_designation,
    compare_identifier,
    compare_masked,
    compare_name,
    compare_org,
    compare_specialization,
    compare_text,
    compare_year,
    parse_period,
)
from verifyai.modules.discrepancies.normalization import (
    Mapping as NormMapping,
)

RULESET_VERSION = "prelim-rules-v2"  # v2: resumes compared
LOW_CONFIDENCE_THRESHOLD = 0.6
GAP_THRESHOLD_DAYS = 90
OVERLAP_TOLERANCE_DAYS = 0


class DiscrepancyCode(StrEnum):
    MISSING_DOCUMENT = "MISSING_DOCUMENT"
    MISSING_FIELD = "MISSING_FIELD"
    LOW_EXTRACTION_CONFIDENCE = "LOW_EXTRACTION_CONFIDENCE"
    NAME_MISMATCH = "NAME_MISMATCH"
    NAME_VARIATION = "NAME_VARIATION"  # same name, different form (initial / word order)
    EMPLOYER_NAME_MISMATCH = "EMPLOYER_NAME_MISMATCH"
    EMPLOYEE_ID_MISMATCH = "EMPLOYEE_ID_MISMATCH"
    DESIGNATION_MISMATCH = "DESIGNATION_MISMATCH"
    EMPLOYMENT_START_DATE_MISMATCH = "EMPLOYMENT_START_DATE_MISMATCH"
    EMPLOYMENT_END_DATE_MISMATCH = "EMPLOYMENT_END_DATE_MISMATCH"
    EMPLOYMENT_GAP = "EMPLOYMENT_GAP"
    EMPLOYMENT_OVERLAP = "EMPLOYMENT_OVERLAP"
    INSTITUTION_MISMATCH = "INSTITUTION_MISMATCH"
    DEGREE_MISMATCH = "DEGREE_MISMATCH"
    SPECIALIZATION_MISMATCH = "SPECIALIZATION_MISMATCH"
    GRADUATION_YEAR_MISMATCH = "GRADUATION_YEAR_MISMATCH"
    UAN_EMPLOYER_MISMATCH = "UAN_EMPLOYER_MISMATCH"
    UAN_PERIOD_MISMATCH = "UAN_PERIOD_MISMATCH"
    CROSS_DOCUMENT_MISMATCH = "CROSS_DOCUMENT_MISMATCH"


class Impact(StrEnum):
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    INCOMPLETE = "INCOMPLETE"


class RowResult(StrEnum):
    NO_MISMATCH_DETECTED = "NO_MISMATCH_DETECTED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    INCOMPLETE = "INCOMPLETE"
    NOT_COMPARED = "NOT_COMPARED"


class CellMatch(StrEnum):
    BASELINE = "BASELINE"  # the candidate's declared value (the comparison reference)
    EXACT = "EXACT"
    NORMALIZED = "NORMALIZED"  # possible match after an approved mapping
    MISMATCH = "MISMATCH"
    MISSING = "MISSING"  # expected but not available
    NOT_APPLICABLE = "NOT_APPLICABLE"  # this source does not carry this field


class SubjectType(StrEnum):
    CASE = "CASE"
    PROFILE = "PROFILE"
    EMPLOYMENT = "EMPLOYMENT"
    EDUCATION = "EDUCATION"
    DOCUMENT = "DOCUMENT"


class EvidenceSource(StrEnum):
    CANDIDATE_DECLARED = "CANDIDATE_DECLARED"
    DOCUMENT = "DOCUMENT"
    REQUIREMENT = "REQUIREMENT"


TITLES: dict[DiscrepancyCode, str] = {
    DiscrepancyCode.MISSING_DOCUMENT: "Required document not provided",
    DiscrepancyCode.MISSING_FIELD: "Expected information not found in a document",
    DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE: "Document reading needs attention",
    DiscrepancyCode.NAME_MISMATCH: "Name differs across sources",
    DiscrepancyCode.NAME_VARIATION: "Name appears in a different form",
    DiscrepancyCode.EMPLOYER_NAME_MISMATCH: "Employer name differs",
    DiscrepancyCode.EMPLOYEE_ID_MISMATCH: "Employee ID differs",
    DiscrepancyCode.DESIGNATION_MISMATCH: "Designation differs",
    DiscrepancyCode.EMPLOYMENT_START_DATE_MISMATCH: "Employment start date differs",
    DiscrepancyCode.EMPLOYMENT_END_DATE_MISMATCH: "Employment end date differs",
    DiscrepancyCode.EMPLOYMENT_GAP: "Gap between declared employments",
    DiscrepancyCode.EMPLOYMENT_OVERLAP: "Declared employments overlap",
    DiscrepancyCode.INSTITUTION_MISMATCH: "Institution differs",
    DiscrepancyCode.DEGREE_MISMATCH: "Degree differs",
    DiscrepancyCode.SPECIALIZATION_MISMATCH: "Specialization differs",
    DiscrepancyCode.GRADUATION_YEAR_MISMATCH: "Graduation year differs",
    DiscrepancyCode.UAN_EMPLOYER_MISMATCH: (
        "UAN/EPFO establishment differs from the declared employer"
    ),
    DiscrepancyCode.UAN_PERIOD_MISMATCH: "UAN/EPFO period differs from the declared employment",
    DiscrepancyCode.CROSS_DOCUMENT_MISMATCH: "Sources do not agree",
}


# --- input snapshot ------------------------------------------------------------------------------


@dataclass(frozen=True)
class DeclaredProfile:
    id: str
    full_name: str
    other_names: str | None = None
    date_of_birth: date | None = None
    uan_masked: str | None = None  # last four digits only, e.g. XXXXXXXX1234


@dataclass(frozen=True)
class DeclaredEmployment:
    id: str
    employer_name: str
    designation: str
    start_date: date
    end_date: date | None = None  # None = current employer
    employee_id: str | None = None


@dataclass(frozen=True)
class DeclaredEducation:
    id: str
    institution: str
    degree: str
    graduation_year: int
    university: str | None = None
    specialization: str | None = None


@dataclass(frozen=True)
class DocField:
    """A field as it stands after human review. ``value`` is None when the field was not found,
    was marked unavailable / not usable, or has not been reviewed."""

    field_id: str
    name: str
    value: str | None
    review_status: str
    confidence: float = 1.0
    from_ai: bool = True  # True: the original AI value (approved as-is); False: analyst-corrected
    page: int | None = None
    evidence_text: str | None = None


@dataclass(frozen=True)
class DocEvidence:
    document_id: str
    document_type: EvidenceType
    filename: str = ""
    employment_id: str | None = None
    education_id: str | None = None
    analysis_status: str | None = "COMPLETED"  # None = not analysed
    quality: str | None = "READABLE"
    classified_type: str | None = None
    fields: Mapping[str, DocField] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return EVIDENCE_CATALOGUE[self.document_type][1]

    def get(self, name: str) -> DocField | None:
        f = self.fields.get(name)
        return f if f is not None and f.value is not None else None

    def has(self, name: str) -> bool:
        return name in self.fields

    @property
    def usable(self) -> bool:
        return self.analysis_status not in (None, "FAILED") and self.quality not in (
            "UNREADABLE",
            None,
        )


@dataclass(frozen=True)
class CaseEvidence:
    today: date
    profile: DeclaredProfile | None = None
    employments: tuple[DeclaredEmployment, ...] = ()
    educations: tuple[DeclaredEducation, ...] = ()
    documents: tuple[DocEvidence, ...] = ()
    required_types: frozenset[EvidenceType] = frozenset()


# --- output --------------------------------------------------------------------------------


@dataclass(frozen=True)
class EvidenceRef:
    source: EvidenceSource
    label: str
    value: str | None = None
    field_name: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    document_id: str | None = None
    document_type: str | None = None
    field_id: str | None = None
    page: int | None = None
    evidence_text: str | None = None
    review_status: str | None = None
    # Extraction confidence (0..1) of a document value; None for declared values/requirements.
    confidence: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: (v.value if isinstance(v, StrEnum) else v) for k, v in asdict(self).items()}


@dataclass(frozen=True)
class Finding:
    code: DiscrepancyCode
    impact: Impact
    subject_type: SubjectType
    subject_id: str | None
    field_name: str | None
    explanation: str
    evidence: tuple[EvidenceRef, ...]
    rule_id: str

    def __post_init__(self) -> None:
        if not self.evidence:
            raise ValueError("A discrepancy must reference at least one piece of evidence")

    @property
    def title(self) -> str:
        return TITLES[self.code]


@dataclass
class Cell:
    column: str
    value: str | None
    match: CellMatch
    normalized: str | None = None
    mappings: tuple[str, ...] = ()
    document_id: str | None = None
    field_id: str | None = None
    review_status: str | None = None
    # Extraction confidence (0..1) of the document value compared; None for declared values.
    confidence: float | None = None


@dataclass
class Row:
    key: str
    label: str
    cells: list[Cell]
    result: RowResult = RowResult.NOT_COMPARED
    codes: list[str] = field(default_factory=list)
    reason: str = ""  # why the row has its result, in plain words (finding text when it differs)


@dataclass
class Column:
    key: str
    label: str
    source: EvidenceSource
    document_id: str | None = None
    document_type: str | None = None


@dataclass
class Section:
    key: str
    title: str
    subject_type: SubjectType
    subject_id: str | None
    columns: list[Column]
    rows: list[Row]


@dataclass
class EngineResult:
    ruleset_version: str
    outcome: PreliminaryOutcome
    findings: list[Finding]
    sections: list[Section]

    def matrix(self) -> list[dict[str, Any]]:
        def conv(o: Any) -> Any:
            if isinstance(o, StrEnum):
                return o.value
            if isinstance(o, list):
                return [conv(x) for x in o]
            if isinstance(o, tuple):
                return [conv(x) for x in o]
            if isinstance(o, dict):
                return {k: conv(v) for k, v in o.items()}
            return o

        return [conv(asdict(s)) for s in self.sections]

    def summary(self) -> dict[str, Any]:
        by_code: dict[str, int] = {}
        for f in self.findings:
            by_code[f.code.value] = by_code.get(f.code.value, 0) + 1
        return {
            "findings": len(self.findings),
            "incomplete": sum(1 for f in self.findings if f.impact == Impact.INCOMPLETE),
            "review_required": sum(1 for f in self.findings if f.impact == Impact.REVIEW_REQUIRED),
            "by_code": dict(sorted(by_code.items())),
        }


def outcome_for(findings: list[Finding]) -> PreliminaryOutcome:
    if any(f.impact == Impact.INCOMPLETE for f in findings):
        return PreliminaryOutcome.INCOMPLETE
    if findings:
        return PreliminaryOutcome.REVIEW_REQUIRED
    return PreliminaryOutcome.NO_MISMATCH_DETECTED


# --- comparison specs ---------------------------------------------------------------------------

_E = EvidenceType
EMPLOYMENT_DOC_TYPES = (
    _E.EXPERIENCE_LETTER, _E.RELIEVING_LETTER, _E.PAYSLIP, _E.UAN_EPFO_EVIDENCE, _E.OFFER_LETTER,
    _E.RESUME,
)  # fmt: skip
EDUCATION_DOC_TYPES = (_E.DEGREE_CERTIFICATE, _E.MARKSHEET, _E.RESUME)
# A resume is free-form: it takes part in a row only when it actually states the value, it is
# placed with a declared entry only when it names the employer / qualification, and a value it
# does not state is never "missing" (no INCOMPLETE finding comes from a resume).
SUPPLEMENTARY_DOC_TYPES = frozenset({_E.RESUME})
PER_EMPLOYER_DOCUMENTS = (_E.EXPERIENCE_LETTER, _E.RELIEVING_LETTER)

# Which comparison rows each employment document type takes part in.
_EMPLOYMENT_ROWS: dict[EvidenceType, tuple[str, ...]] = {
    _E.EXPERIENCE_LETTER: ("employer", "employeeId", "designation", "startDate", "endDate"),
    _E.RELIEVING_LETTER: ("employer", "employeeId", "designation", "startDate", "endDate"),
    _E.PAYSLIP: ("employer", "employeeId", "designation", "payPeriod"),
    _E.UAN_EPFO_EVIDENCE: ("employer", "startDate", "endDate"),
    _E.OFFER_LETTER: ("employer", "employeeId"),
    _E.RESUME: ("employer", "designation", "startDate", "endDate"),
}
# Rows without which the document cannot support the comparison (missing -> INCOMPLETE).
_EMPLOYMENT_KEY_ROWS: dict[EvidenceType, tuple[str, ...]] = {
    _E.EXPERIENCE_LETTER: ("employer", "designation", "startDate", "endDate"),
    _E.RELIEVING_LETTER: ("employer", "endDate"),
    _E.PAYSLIP: ("employer", "payPeriod"),
    _E.UAN_EPFO_EVIDENCE: ("employer",),
    _E.OFFER_LETTER: ("employer",),
    _E.RESUME: (),
}
_EDUCATION_ROWS: dict[EvidenceType, tuple[str, ...]] = {
    _E.DEGREE_CERTIFICATE: (
        "institution", "university", "degree", "specialization", "graduationYear",
    ),
    _E.MARKSHEET: ("institution", "university", "degree", "specialization"),
    _E.RESUME: ("institution", "university", "degree", "graduationYear"),
}  # fmt: skip
_EDUCATION_KEY_ROWS: dict[EvidenceType, tuple[str, ...]] = {
    _E.DEGREE_CERTIFICATE: ("degree", "graduationYear"),
    _E.MARKSHEET: (),
    _E.RESUME: (),
}
_IDENTITY_KEY_ROWS: dict[EvidenceType, tuple[str, ...]] = {
    _E.IDENTITY_DOCUMENT: ("fullName",),
    _E.RESUME: ("fullName",),
}

ROW_LABELS = {
    "fullName": "Full name",
    "dateOfBirth": "Date of birth",
    "uan": "UAN (last 4 digits)",
    "employer": "Employer",
    "employeeId": "Employee ID",
    "designation": "Designation",
    "startDate": "Start date",
    "endDate": "End date",
    "payPeriod": "Pay period",
    "institution": "Institution",
    "university": "University",
    "degree": "Degree",
    "specialization": "Specialization",
    "graduationYear": "Graduation year",
}

Comparator = Callable[[Any, Any], Comparison]


@dataclass
class _DocValue:
    """A document value for one comparison row (possibly derived, e.g. from a UAN period)."""

    display: str
    compare: str
    source: DocField


def _q(v: object) -> str:
    return f"“{v}”"


class _Engine:
    def __init__(self, ev: CaseEvidence) -> None:
        self.ev = ev
        self.findings: list[Finding] = []
        self.sections: list[Section] = []
        self.employments = sorted(ev.employments, key=lambda e: (e.start_date, e.id))
        self.educations = sorted(ev.educations, key=lambda e: (-e.graduation_year, e.id))

    # --- evidence references --------------------------------------------------------------

    @staticmethod
    def _declared(
        entity_type: str, entity_id: str | None, field_name: str, value: Any
    ) -> EvidenceRef:
        return EvidenceRef(
            source=EvidenceSource.CANDIDATE_DECLARED, label="Candidate declared",
            value=None if value is None else str(value), field_name=field_name,
            entity_type=entity_type, entity_id=entity_id,
        )  # fmt: skip

    @staticmethod
    def _doc(doc: DocEvidence, f: DocField | None = None, value: str | None = None) -> EvidenceRef:
        return EvidenceRef(
            source=EvidenceSource.DOCUMENT, label=doc.label,
            value=value if value is not None else (f.value if f else None),
            field_name=f.name if f else None, document_id=doc.document_id,
            document_type=doc.document_type.value, field_id=f.field_id if f else None,
            page=f.page if f else None, evidence_text=f.evidence_text if f else None,
            review_status=f.review_status if f else None,
            confidence=round(f.confidence, 4) if f else None,
        )  # fmt: skip

    @staticmethod
    def _requirement(t: EvidenceType) -> EvidenceRef:
        return EvidenceRef(
            source=EvidenceSource.REQUIREMENT, label="Required evidence for this case",
            value=EVIDENCE_CATALOGUE[t][1], entity_type="REQUIREMENT", document_type=t.value,
        )  # fmt: skip

    def _add(
        self, code: DiscrepancyCode, impact: Impact, subject: tuple[SubjectType, str | None],
        field_name: str | None, explanation: str, evidence: list[EvidenceRef], rule_id: str,
    ) -> None:  # fmt: skip
        self.findings.append(
            Finding(code, impact, subject[0], subject[1], field_name, explanation,
                    tuple(evidence), rule_id)
        )  # fmt: skip

    # --- generic row comparison ------------------------------------------------------------

    def _compare_row(
        self, *, section: Section, subject: tuple[SubjectType, str | None], entity_type: str,
        row_key: str, declared: Any, declared_display: str | None,
        docs: list[tuple[DocEvidence, bool]],
        doc_value: Callable[[DocEvidence], _DocValue | None],
        compare: Comparator, code: DiscrepancyCode,
        key_rows: Mapping[EvidenceType, tuple[str, ...]],
        rule: str, code_for_doc: Callable[[DocEvidence], DiscrepancyCode] | None = None,
    ) -> None:  # fmt: skip
        """Compares one field across the declared value and each document column.

        ``docs`` is every column of the section with a flag saying whether the document type
        takes part in this row. Mismatches against the declared value raise ``code`` (or the
        code chosen per document); when nothing was declared, documents are compared with each
        other (CROSS_DOCUMENT_MISMATCH)."""
        cells = [
            Cell("candidate", declared_display,
                 CellMatch.BASELINE if declared is not None else CellMatch.MISSING)
        ]  # fmt: skip
        mismatched: dict[DiscrepancyCode, list[tuple[DocEvidence, _DocValue]]] = {}
        reference: tuple[DocEvidence, _DocValue] | None = None
        cross: list[tuple[DocEvidence, _DocValue]] = []
        for doc, applies in docs:
            col = doc.document_id
            if not applies:
                cells.append(Cell(col, None, CellMatch.NOT_APPLICABLE, document_id=col))
                continue
            dv = doc_value(doc) if doc.usable else None
            if dv is None:
                cells.append(Cell(col, None, CellMatch.MISSING, document_id=col))
                is_key = row_key in key_rows.get(doc.document_type, ())
                if is_key and doc.usable and declared != "present":
                    f = doc.fields.get(self._source_field(doc, row_key))
                    self._add(
                        DiscrepancyCode.MISSING_FIELD, Impact.INCOMPLETE, subject, row_key,
                        f"{ROW_LABELS[row_key]} was not available in the {doc.label.lower()}"
                        + (" (marked by the analyst as not in the document or not usable)."
                           if f is not None and f.review_status not in ("PENDING", "AUTO_EXCLUDED")
                           else " (it could not be read clearly)."
                           if f is not None and f.review_status == "AUTO_EXCLUDED" else "."),
                        [self._doc(doc, f), *( [self._declared(entity_type, subject[1], row_key,
                         declared_display)] if declared is not None else [])],
                        f"{rule}.MISSING_FIELD",
                    )  # fmt: skip
                continue
            if declared is not None:
                c = compare(declared, dv.compare)
            elif reference is None:
                reference = (doc, dv)
                c = Comparison(MatchLevel.EXACT, dv.compare, dv.compare)
            else:
                c = compare(reference[1].compare, dv.compare)
                if not c.matched:
                    cross.append((doc, dv))
            match = {MatchLevel.EXACT: CellMatch.EXACT, MatchLevel.NORMALIZED: CellMatch.NORMALIZED,
                     MatchLevel.MISMATCH: CellMatch.MISMATCH}[c.level]  # fmt: skip
            cells.append(
                Cell(col, dv.display, match, normalized=c.right,
                     mappings=tuple(m.value for m in c.mappings), document_id=col,
                     field_id=dv.source.field_id, review_status=dv.source.review_status,
                     confidence=round(dv.source.confidence, 4))
            )  # fmt: skip
            if declared is not None and not c.matched:
                doc_code = code_for_doc(doc) if code_for_doc else code
                mismatched.setdefault(doc_code, []).append((doc, dv))
            if dv.source.from_ai and dv.source.confidence < LOW_CONFIDENCE_THRESHOLD:
                self._add(
                    DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE, Impact.REVIEW_REQUIRED, subject,
                    row_key,
                    f"{ROW_LABELS[row_key]} on the {doc.label.lower()} was read with low "
                    f"confidence ({round(dv.source.confidence * 100)}%) and approved without "
                    "correction. Check it against the original document.",
                    [self._doc(doc, dv.source)], f"{rule}.LOW_CONFIDENCE",
                )  # fmt: skip
        for doc_code, items in mismatched.items():
            shown = "; ".join(f"{d.label} shows {_q(v.display)}" for d, v in items)
            self._add(
                doc_code, Impact.REVIEW_REQUIRED, subject, row_key,
                f"Candidate declared {_q(declared_display)}; {shown}.",
                [self._declared(entity_type, subject[1], row_key, declared_display),
                 *(self._doc(d, v.source, v.display) for d, v in items)],
                rule,
            )  # fmt: skip
        if cross and reference is not None:
            items = [reference, *cross]
            shown = "; ".join(f"{d.label} shows {_q(v.display)}" for d, v in items)
            self._add(
                DiscrepancyCode.CROSS_DOCUMENT_MISMATCH, Impact.REVIEW_REQUIRED, subject, row_key,
                f"{ROW_LABELS[row_key]} was not declared and the documents differ: {shown}.",
                [self._doc(d, v.source, v.display) for d, v in items], f"{rule}.CROSS_DOCUMENT",
            )  # fmt: skip
        section.rows.append(Row(row_key, ROW_LABELS[row_key], cells))

    @staticmethod
    def _source_field(doc: DocEvidence, row_key: str) -> str:
        if doc.document_type == _E.UAN_EPFO_EVIDENCE:
            return {"employer": "establishmentName", "startDate": "visibleJoiningPeriod",
                    "endDate": "visibleExitPeriod"}.get(row_key, row_key)  # fmt: skip
        return {"employer": "employerName", "fullName": "candidateName", "uan": "maskedUan"}.get(
            row_key, row_key
        )

    @staticmethod
    def _plain(doc: DocEvidence, name: str) -> _DocValue | None:
        f = doc.get(name)
        return _DocValue(f.value, f.value, f) if f and f.value else None

    # --- identity ----------------------------------------------------------------------------

    def identity(self) -> None:
        p = self.ev.profile
        docs = [
            d for d in self.ev.documents
            if d.has("candidateName") or d.has("dateOfBirth") or d.has("maskedUan")
        ]  # fmt: skip
        if p is None and not docs:
            return
        section = Section("identity", "Candidate identity", SubjectType.PROFILE,
                          p.id if p else None, self._columns(docs), [])  # fmt: skip
        subject = (SubjectType.PROFILE, p.id if p else None)

        def name_cmp(a: Any, b: Any) -> Comparison:
            c = compare_name(a, b)
            if not c.matched and p is not None and p.other_names:
                alt = compare_name(p.other_names, b)
                if alt.matched:
                    return Comparison(
                        MatchLevel.NORMALIZED,
                        alt.left,
                        alt.right,
                        (*alt.mappings, NormMapping.DECLARED_OTHER_NAME),
                    )
            return c

        def name_code(d: DocEvidence) -> DiscrepancyCode:
            dv = self._plain(d, "candidateName")
            if p is not None and dv is not None and is_name_variation(p.full_name, dv.compare):
                return DiscrepancyCode.NAME_VARIATION
            return DiscrepancyCode.NAME_MISMATCH

        self._compare_row(
            section=section, subject=subject, entity_type="PROFILE", row_key="fullName",
            declared=p.full_name if p else None, declared_display=p.full_name if p else None,
            docs=[(d, d.has("candidateName")) for d in docs],
            doc_value=lambda d: self._plain(d, "candidateName"), compare=name_cmp,
            code=DiscrepancyCode.NAME_MISMATCH, key_rows=_IDENTITY_KEY_ROWS, rule="ID.NAME.v1",
            code_for_doc=name_code,
        )  # fmt: skip
        if any(_carries(d, "dateOfBirth") for d in docs):
            dob = p.date_of_birth if p else None
            self._compare_row(
                section=section, subject=subject, entity_type="PROFILE", row_key="dateOfBirth",
                declared=dob, declared_display=dob.isoformat() if dob else None,
                docs=[(d, _carries(d, "dateOfBirth")) for d in docs],
                doc_value=lambda d: self._plain(d, "dateOfBirth"), compare=compare_dates,
                code=DiscrepancyCode.CROSS_DOCUMENT_MISMATCH, key_rows={}, rule="ID.DOB.v1",
            )  # fmt: skip
        if any(d.has("maskedUan") for d in docs):
            uan = p.uan_masked if p else None
            self._compare_row(
                section=section, subject=subject, entity_type="PROFILE", row_key="uan",
                declared=uan, declared_display=uan,
                docs=[(d, d.has("maskedUan")) for d in docs],
                doc_value=lambda d: self._plain(d, "maskedUan"), compare=compare_masked,
                code=DiscrepancyCode.CROSS_DOCUMENT_MISMATCH, key_rows={}, rule="ID.UAN.v1",
            )  # fmt: skip
        self.sections.append(section)

    @staticmethod
    def _columns(docs: list[DocEvidence]) -> list[Column]:
        cols = [Column("candidate", "Candidate declared", EvidenceSource.CANDIDATE_DECLARED)]
        seen: dict[EvidenceType, int] = {}
        for d in docs:
            seen[d.document_type] = seen.get(d.document_type, 0) + 1
        counter: dict[EvidenceType, int] = {}
        for d in docs:
            counter[d.document_type] = counter.get(d.document_type, 0) + 1
            n = counter[d.document_type]
            label = d.label if seen[d.document_type] == 1 else f"{d.label} ({n})"
            cols.append(Column(d.document_id, label, EvidenceSource.DOCUMENT, d.document_id,
                               d.document_type.value))  # fmt: skip
        return cols

    # --- association ----------------------------------------------------------------------------

    def _associate(
        self, types: tuple[EvidenceType, ...], entries: list[Any],
        link: Callable[[DocEvidence], str | None], names: Callable[[DocEvidence], list[str]],
        entry_names: Callable[[Any], list[str]],
    ) -> tuple[dict[str, list[DocEvidence]], list[DocEvidence]]:  # fmt: skip
        by_entry: dict[str, list[DocEvidence]] = {e.id: [] for e in entries}
        loose: list[DocEvidence] = []
        for doc in self.ev.documents:
            if doc.document_type not in types:
                continue
            if doc.document_type in SUPPLEMENTARY_DOC_TYPES and not [n for n in names(doc) if n]:
                continue  # a resume that names no employer / qualification is not compared
            linked = link(doc)
            if linked in by_entry:
                by_entry[linked].append(doc)
                continue
            doc_names = [n for n in names(doc) if n]
            hits = [e for e in entries
                    if any(compare_org(a, b).matched for a in entry_names(e) if a
                           for b in doc_names)]  # fmt: skip
            if len(hits) == 1:
                by_entry[hits[0].id].append(doc)
            elif len(entries) == 1:
                by_entry[entries[0].id].append(doc)
            else:
                loose.append(doc)
        return by_entry, loose

    # --- employment -----------------------------------------------------------------------------

    def _employment_value(self, doc: DocEvidence, row: str) -> _DocValue | None:
        if doc.document_type == _E.UAN_EPFO_EVIDENCE:
            if row == "employer":
                return self._plain(doc, "establishmentName")
            direct = self._plain(doc, "visibleJoiningPeriod" if row == "startDate"
                                 else "visibleExitPeriod")  # fmt: skip
            if direct:
                return direct
            period = doc.get("visibleEmploymentPeriod")
            if period is None:
                return None
            start, end, present = parse_period(period.value)
            if row == "startDate" and start:
                return _DocValue(start.iso, start.iso, period)
            if row == "endDate":
                if present:
                    return _DocValue("Present", "present", period)
                if end:
                    return _DocValue(end.iso, end.iso, period)
            return None
        return self._plain(doc, "employerName" if row == "employer" else row)

    def employment(self) -> None:
        by_entry, loose = self._associate(
            EMPLOYMENT_DOC_TYPES, self.employments, lambda d: d.employment_id,
            lambda d: [v.display] if (v := self._employment_value(d, "employer")) else [],
            lambda e: [e.employer_name],
        )  # fmt: skip
        for i, e in enumerate(self.employments, start=1):
            self._employment_section(i, e, by_entry[e.id])
        for doc in loose:
            dv = self._employment_value(doc, "employer")
            declared = [self._declared("EMPLOYMENT", e.id, "employer", e.employer_name)
                        for e in self.employments]  # fmt: skip
            uan = doc.document_type == _E.UAN_EPFO_EVIDENCE
            self._add(
                DiscrepancyCode.UAN_EMPLOYER_MISMATCH if uan
                else DiscrepancyCode.CROSS_DOCUMENT_MISMATCH,
                Impact.REVIEW_REQUIRED, (SubjectType.DOCUMENT, doc.document_id), "employer",
                f"The {doc.label.lower()} "
                + (f"shows {_q(dv.display)}, which" if dv else "")
                + " could not be matched to any declared employer.",
                [self._doc(doc, dv.source if dv else None, dv.display if dv else None), *declared],
                "EMP.ASSOCIATION.v1",
            )  # fmt: skip
        self._timeline()
        self._per_employer_documents(by_entry)

    def _employment_section(self, i: int, e: DeclaredEmployment, docs: list[DocEvidence]) -> None:
        section = Section(f"employment:{e.id}", f"Employment {i}: {e.employer_name}",
                          SubjectType.EMPLOYMENT, e.id, self._columns(docs), [])  # fmt: skip
        subject = (SubjectType.EMPLOYMENT, e.id)

        def common(
            row: str, declared: Any, display: str | None, compare: Comparator,
            code: DiscrepancyCode, rule: str, uan_code: DiscrepancyCode | None = None,
        ) -> None:  # fmt: skip
            def code_for(d: DocEvidence) -> DiscrepancyCode:
                if uan_code and d.document_type == _E.UAN_EPFO_EVIDENCE:
                    return uan_code
                return code

            self._compare_row(
                section=section, subject=subject, entity_type="EMPLOYMENT", row_key=row,
                declared=declared, declared_display=display,
                docs=[(d, row in _EMPLOYMENT_ROWS[d.document_type]
                       and (d.document_type not in SUPPLEMENTARY_DOC_TYPES
                            or self._employment_value(d, row) is not None)) for d in docs],
                doc_value=lambda d: self._employment_value(d, row), compare=compare,
                code=code, key_rows=_EMPLOYMENT_KEY_ROWS, rule=rule, code_for_doc=code_for,
            )  # fmt: skip

        common("employer", e.employer_name, e.employer_name, compare_org,
               DiscrepancyCode.EMPLOYER_NAME_MISMATCH, "EMP.EMPLOYER.v1",
               DiscrepancyCode.UAN_EMPLOYER_MISMATCH)  # fmt: skip
        common(
            "employeeId",
            e.employee_id,
            e.employee_id,
            compare_identifier,
            DiscrepancyCode.EMPLOYEE_ID_MISMATCH,
            "EMP.EMPLOYEE_ID.v1",
        )
        common(
            "designation",
            e.designation,
            e.designation,
            compare_designation,
            DiscrepancyCode.DESIGNATION_MISMATCH,
            "EMP.DESIGNATION.v1",
        )
        common("startDate", e.start_date, e.start_date.isoformat(), compare_dates,
               DiscrepancyCode.EMPLOYMENT_START_DATE_MISMATCH, "EMP.START_DATE.v1",
               DiscrepancyCode.UAN_PERIOD_MISMATCH)  # fmt: skip
        # A current employer is declared with no end date: "Present" matches; any end date
        # shown on a document differs from the declaration.
        end_declared: Any = e.end_date if e.end_date else "present"
        common("endDate", end_declared,
               e.end_date.isoformat() if e.end_date else "Present (current employer)",
               _end_compare, DiscrepancyCode.EMPLOYMENT_END_DATE_MISMATCH, "EMP.END_DATE.v1",
               DiscrepancyCode.UAN_PERIOD_MISMATCH)  # fmt: skip
        if any(d.document_type == _E.PAYSLIP for d in docs):
            self._pay_period_row(section, subject, e, docs)
        self.sections.append(section)

    def _pay_period_row(
        self, section: Section, subject: tuple[SubjectType, str | None],
        e: DeclaredEmployment, docs: list[DocEvidence],
    ) -> None:  # fmt: skip
        end = PartialDate.parse(e.end_date or self.ev.today)
        start = PartialDate.parse(e.start_date)
        assert start and end
        display = f"{start.iso[:7]} to {end.iso[:7] if e.end_date else 'present'}"
        cells = [Cell("candidate", display, CellMatch.BASELINE)]
        outside: list[tuple[DocEvidence, DocField]] = []
        for d in docs:
            if d.document_type != _E.PAYSLIP:
                cells.append(Cell(d.document_id, None, CellMatch.NOT_APPLICABLE,
                                  document_id=d.document_id))  # fmt: skip
                continue
            f = d.get("payPeriod") if d.usable else None
            month = PartialDate.parse(f.value) if f and f.value else None
            if f is None or month is None:
                cells.append(Cell(d.document_id, f.value if f else None, CellMatch.MISSING,
                                  document_id=d.document_id))  # fmt: skip
                if d.usable:
                    self._add(
                        DiscrepancyCode.MISSING_FIELD, Impact.INCOMPLETE, subject, "payPeriod",
                        "The pay period was not available in the payslip.",
                        [self._doc(d, d.fields.get("payPeriod"))],
                        "EMP.PAY_PERIOD.v1.MISSING_FIELD",
                    )  # fmt: skip
                continue
            within = start.month_key <= month.month_key <= end.month_key
            match = CellMatch.EXACT if within else CellMatch.MISMATCH
            cells.append(Cell(d.document_id, f.value, match,
                              normalized=month.iso, document_id=d.document_id,
                              field_id=f.field_id, review_status=f.review_status))  # fmt: skip
            if not within:
                outside.append((d, f))
        if outside:
            self._add(
                DiscrepancyCode.CROSS_DOCUMENT_MISMATCH, Impact.REVIEW_REQUIRED, subject,
                "payPeriod",
                "Payslip period falls outside the declared employment period ("
                + display + "): " + "; ".join(_q(f.value) for _, f in outside) + ".",
                [self._declared("EMPLOYMENT", e.id, "payPeriod", display),
                 *(self._doc(d, f) for d, f in outside)],
                "EMP.PAY_PERIOD.v1",
            )  # fmt: skip
        section.rows.append(Row("payPeriod", "Pay period (within employment)", cells))

    def _timeline(self) -> None:
        ems = self.employments
        today = self.ev.today

        def ref(e: DeclaredEmployment) -> EvidenceRef:
            end = e.end_date.isoformat() if e.end_date else "present"
            period = f"{e.employer_name}: {e.start_date.isoformat()} to {end}"
            return self._declared("EMPLOYMENT", e.id, "period", period)

        for i, a in enumerate(ems):
            for b in ems[i + 1 :]:
                a_end = a.end_date or today
                overlap = (min(a_end, b.end_date or today) - b.start_date).days + 1
                if b.start_date <= a_end and overlap > OVERLAP_TOLERANCE_DAYS:
                    self._add(
                        DiscrepancyCode.EMPLOYMENT_OVERLAP, Impact.REVIEW_REQUIRED,
                        (SubjectType.EMPLOYMENT, b.id), None,
                        f"The declared periods at {_q(a.employer_name)} and "
                        f"{_q(b.employer_name)} overlap by {overlap} day(s).",
                        [ref(a), ref(b)], "TIMELINE.OVERLAP.v1",
                    )  # fmt: skip
        latest_end: date | None = None
        latest: DeclaredEmployment | None = None
        for e in ems:
            if latest is not None and latest_end is not None:
                gap = (e.start_date - latest_end).days - 1
                if gap > GAP_THRESHOLD_DAYS:
                    self._add(
                        DiscrepancyCode.EMPLOYMENT_GAP, Impact.REVIEW_REQUIRED,
                        (SubjectType.EMPLOYMENT, e.id), None,
                        f"There are {gap} days between the end of the declared employment at "
                        f"{_q(latest.employer_name)} and the start at {_q(e.employer_name)}. "
                        "A gap is not a discrepancy by itself; it may need an explanation.",
                        [ref(latest), ref(e)], "TIMELINE.GAP.v1",
                    )  # fmt: skip
            e_end = e.end_date or today
            if latest_end is None or e_end > latest_end:
                latest_end, latest = e_end, e

    def _per_employer_documents(self, by_entry: dict[str, list[DocEvidence]]) -> None:
        present = {d.document_type for d in self.ev.documents}
        for t in PER_EMPLOYER_DOCUMENTS:
            if t not in self.ev.required_types or t not in present:
                continue  # a type with no document at all is reported once, at case level
            for e in self.employments:
                if e.end_date is None:
                    continue  # not expected from a current employer
                if not any(d.document_type == t for d in by_entry[e.id]):
                    self._add(
                        DiscrepancyCode.MISSING_DOCUMENT, Impact.INCOMPLETE,
                        (SubjectType.EMPLOYMENT, e.id), t.value,
                        f"No {EVIDENCE_CATALOGUE[t][1].lower()} was provided for the declared "
                        f"employment at {_q(e.employer_name)}.",
                        [self._requirement(t),
                         self._declared("EMPLOYMENT", e.id, "employer", e.employer_name)],
                        "DOCS.PER_EMPLOYER.v1",
                    )  # fmt: skip

    # --- education --------------------------------------------------------------------------------

    def education(self) -> None:
        by_entry, loose = self._associate(
            EDUCATION_DOC_TYPES, self.educations, lambda d: d.education_id,
            lambda d: [f.value for n in ("institution", "university")
                       if (f := d.get(n)) and f.value],
            lambda e: [e.institution, e.university],
        )  # fmt: skip
        for i, e in enumerate(self.educations, start=1):
            docs = by_entry[e.id]
            section = Section(f"education:{e.id}", f"Education {i}: {e.degree}",
                              SubjectType.EDUCATION, e.id, self._columns(docs), [])  # fmt: skip
            subject = (SubjectType.EDUCATION, e.id)
            for row, declared, compare, code in (
                ("institution", e.institution, compare_org, DiscrepancyCode.INSTITUTION_MISMATCH),
                ("university", e.university, compare_org, DiscrepancyCode.INSTITUTION_MISMATCH),
                ("degree", e.degree, compare_degree, DiscrepancyCode.DEGREE_MISMATCH),
                ("specialization", e.specialization, compare_specialization,
                 DiscrepancyCode.SPECIALIZATION_MISMATCH),
                ("graduationYear", e.graduation_year, compare_year,
                 DiscrepancyCode.GRADUATION_YEAR_MISMATCH),
            ):  # fmt: skip
                self._compare_row(
                    section=section, subject=subject, entity_type="EDUCATION", row_key=row,
                    declared=declared, declared_display=None if declared is None else str(declared),
                    docs=[(d, row in _EDUCATION_ROWS[d.document_type]
                           and (d.document_type not in SUPPLEMENTARY_DOC_TYPES
                                or d.get(row) is not None)) for d in docs],
                    doc_value=self._education_value(row), compare=compare, code=code,
                    key_rows=_EDUCATION_KEY_ROWS, rule=f"EDU.{row.upper()}.v1",
                )  # fmt: skip
            for d in docs:
                # Either the institution or the university is enough to place the document.
                if (
                    d.usable
                    and d.document_type not in SUPPLEMENTARY_DOC_TYPES
                    and not (d.get("institution") or d.get("university"))
                ):
                    self._add(
                        DiscrepancyCode.MISSING_FIELD, Impact.INCOMPLETE, subject, "institution",
                        f"Neither the institution nor the university was available in the "
                        f"{d.label.lower()}.",
                        [self._doc(d, d.fields.get("institution"))],
                        "EDU.INSTITUTION.v1.MISSING_FIELD",
                    )  # fmt: skip
            self.sections.append(section)
        for doc in loose:
            names = [f for n in ("institution", "university") if (f := doc.get(n))]
            self._add(
                DiscrepancyCode.CROSS_DOCUMENT_MISMATCH, Impact.REVIEW_REQUIRED,
                (SubjectType.DOCUMENT, doc.document_id), "institution",
                f"The {doc.label.lower()} could not be matched to any declared qualification.",
                [*([self._doc(doc, f) for f in names] or [self._doc(doc)]),
                 *(self._declared("EDUCATION", e.id, "institution", e.institution)
                   for e in self.educations)],
                "EDU.ASSOCIATION.v1",
            )  # fmt: skip

    def _education_value(self, row: str) -> Callable[[DocEvidence], _DocValue | None]:
        return lambda d: self._plain(d, row)

    # --- documents --------------------------------------------------------------------------------

    def documents(self) -> None:
        present = {d.document_type for d in self.ev.documents}
        for t in sorted(self.ev.required_types - present, key=lambda x: x.value):
            self._add(
                DiscrepancyCode.MISSING_DOCUMENT, Impact.INCOMPLETE, (SubjectType.CASE, None),
                t.value, f"No {EVIDENCE_CATALOGUE[t][1].lower()} was provided.",
                [self._requirement(t)], "DOCS.REQUIRED.v1",
            )  # fmt: skip
        for d in self.ev.documents:
            subject = (SubjectType.DOCUMENT, d.document_id)
            ref = [self._doc(d)]
            if d.analysis_status is None or d.analysis_status == "FAILED":
                self._add(DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE, Impact.INCOMPLETE, subject,
                          None, f"The {d.label.lower()} could not be read automatically, so "
                          "nothing from it could be compared.", ref, "DOCS.READING.v1")  # fmt: skip
            elif d.quality == "UNREADABLE":
                self._add(DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE, Impact.INCOMPLETE, subject,
                          None, f"The {d.label.lower()} is unreadable, so nothing from it could "
                          "be compared. A clearer copy may be needed.", ref,
                          "DOCS.READING.v1")  # fmt: skip
            elif d.quality == "INCOMPLETE":
                self._add(DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE, Impact.INCOMPLETE, subject,
                          None, f"Pages or sections of the {d.label.lower()} appear to be "
                          "missing.", ref, "DOCS.READING.v1")  # fmt: skip
            elif d.quality == "LOW_QUALITY" or d.analysis_status == "COMPLETED_WITH_ERRORS":
                self._add(DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE, Impact.REVIEW_REQUIRED,
                          subject, None, f"The {d.label.lower()} was read with low quality or "
                          "partial errors; compared values need careful checking.", ref,
                          "DOCS.READING.v1")  # fmt: skip
            if d.classified_type and d.classified_type not in (d.document_type.value, "UNKNOWN"):
                self._add(
                    DiscrepancyCode.CROSS_DOCUMENT_MISMATCH, Impact.REVIEW_REQUIRED, subject,
                    None, f"This file was provided as a {d.label.lower()} but its content reads "
                    f"like a different document type ({_human(d.classified_type)}).",
                    ref, "DOCS.TYPE.v1",
                )  # fmt: skip

    # --- run ------------------------------------------------------------------------------------

    def run(self) -> EngineResult:
        self.documents()
        self.identity()
        self.employment()
        self.education()
        for s in self.sections:
            for row in s.rows:
                hits = [f for f in self.findings
                        if f.subject_type == s.subject_type and f.subject_id == s.subject_id
                        and f.field_name == row.key]  # fmt: skip
                row.codes = sorted({f.code.value for f in hits})
                if any(f.impact == Impact.INCOMPLETE for f in hits):
                    row.result = RowResult.INCOMPLETE
                elif hits:
                    row.result = RowResult.REVIEW_REQUIRED
                elif any(c.match in (CellMatch.EXACT, CellMatch.NORMALIZED) for c in row.cells):
                    row.result = RowResult.NO_MISMATCH_DETECTED
                else:
                    row.result = RowResult.NOT_COMPARED
                row.reason = _row_reason(row, hits)
        return EngineResult(RULESET_VERSION, outcome_for(self.findings), self.findings,
                            self.sections)  # fmt: skip


def _name_tokens(name: str) -> list[str]:
    return [t for t in "".join(c if c.isalpha() else " " for c in name.upper()).split() if t]


def is_name_variation(a: str, b: str) -> bool:
    """Two different spellings that are plausibly the same name: only an added initial, an
    initial instead of a name, or a different word order (e.g. "Priya Sharma" / "Priya S Sharma"
    / "P Sharma" / "Sharma Priya"). Anything else - a different or extra full word - is not."""
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb or ta == tb:
        return False
    short, long = sorted((ta, tb), key=len)
    if len(short) < 2:
        return False
    remaining = list(long)
    for tok in short:
        hit = next((x for x in remaining if x == tok), None) or next(
            (x for x in remaining
             if (len(x) == 1 or len(tok) == 1) and x[0] == tok[0]), None)  # fmt: skip
        if hit is None:
            return False
        remaining.remove(hit)
    return all(len(x) == 1 for x in remaining)


def _row_reason(row: Row, hits: list[Finding]) -> str:
    """Plain-language reason for a matrix row (the finding text when something differs)."""
    if hits:
        return " ".join(dict.fromkeys(f.explanation for f in hits))
    if row.result == RowResult.NO_MISMATCH_DETECTED:
        if any(c.match == CellMatch.NORMALIZED for c in row.cells):
            return "The values agree after normalising the format (for example abbreviations)."
        if row.cells and row.cells[0].match == CellMatch.BASELINE:
            return "The document values agree with the candidate's declared value."
        return "The document values agree with each other."
    return "There was no document value to compare."


def _carries(doc: DocEvidence, name: str) -> bool:
    """Whether a document takes part in a row: a resume only when it states the value."""
    if doc.document_type in SUPPLEMENTARY_DOC_TYPES:
        return doc.get(name) is not None
    return doc.has(name)


def _human(code: str) -> str:
    return code.replace("_", " ").lower()


def _end_compare(declared: Any, doc_value: Any) -> Comparison:
    if declared == "present" or doc_value == "present":
        same = declared == doc_value
        return Comparison(MatchLevel.EXACT if same else MatchLevel.MISMATCH,
                          str(declared), str(doc_value))  # fmt: skip
    return compare_dates(declared, doc_value)


def evaluate(evidence: CaseEvidence) -> EngineResult:
    """Run every rule over one case snapshot."""
    return _Engine(evidence).run()


__all__ = [
    "RULESET_VERSION", "CaseEvidence", "CellMatch", "DeclaredEducation", "DeclaredEmployment",
    "DeclaredProfile", "DiscrepancyCode", "DocEvidence", "DocField", "EngineResult",
    "EvidenceRef", "EvidenceSource", "Finding", "Impact", "RowResult", "SubjectType",
    "compare_text", "evaluate", "outcome_for",
]  # fmt: skip
