"""Deterministic preliminary comparison rules: every discrepancy code, the evidence matrix,
outcome precedence and the evidence invariant."""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from verifyai.ai.language_policy import find_violations
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.discrepancies.rules import (
    GAP_THRESHOLD_DAYS,
    TITLES,
    CaseEvidence,
    CellMatch,
    DeclaredEducation,
    DeclaredEmployment,
    DeclaredProfile,
    DiscrepancyCode,
    DocEvidence,
    DocField,
    EngineResult,
    EvidenceRef,
    EvidenceSource,
    Finding,
    Impact,
    RowResult,
    SubjectType,
    evaluate,
    outcome_for,
)

TODAY = date(2026, 11, 19)
C = DiscrepancyCode
_ids = itertools.count(1)


def fld(name: str, value: str | None, status: str = "APPROVED", conf: float = 0.95,
        **kw: Any) -> DocField:  # fmt: skip
    return DocField(f"field-{next(_ids)}", name, value, status if value is not None or
                    status != "APPROVED" else "UNAVAILABLE", conf, page=1,
                    evidence_text=f"{name}: {value}" if value else None, **kw)  # fmt: skip


def doc(t: E, fields: dict[str, str | None], *, emp: str | None = None, edu: str | None = None,
        **kw: Any) -> DocEvidence:  # fmt: skip
    return DocEvidence(
        document_id=f"doc-{next(_ids)}", document_type=t, filename=f"{t.value.lower()}.pdf",
        employment_id=emp, education_id=edu, classified_type=kw.pop("classified_type", t.value),
        fields={k: v if isinstance(v, DocField) else fld(k, v) for k, v in fields.items()},
        **kw,
    )  # fmt: skip


PROFILE = DeclaredProfile("profile-1", "Synthetic Candidate", date_of_birth=date(1995, 4, 12),
                          uan_masked="XXXXXXXX1234")  # fmt: skip
EMP = DeclaredEmployment("emp-1", "ABC Technologies Pvt Ltd", "Senior QA Engineer",
                         date(2022, 1, 10), date(2024, 12, 20), employee_id="ABC-77")  # fmt: skip
EDU = DeclaredEducation("edu-1", "Example Institute of Technology", "B.Tech", 2019,
                        university="Example University", specialization="CSE")  # fmt: skip


def letter(**over: str | None) -> DocEvidence:
    fields: dict[str, str | None] = {
        "candidateName": "Synthetic Candidate", "employerName": "ABC Technologies Private Limited",
        "employeeId": "ABC-77", "designation": "Senior QA Engineer", "startDate": "10-01-2022",
        "endDate": "20-12-2024", "issueDate": "01-01-2025",
    }  # fmt: skip
    fields.update(over)
    return doc(E.EXPERIENCE_LETTER, fields, emp="emp-1")


def degree(**over: str | None) -> DocEvidence:
    fields: dict[str, str | None] = {
        "candidateName": "Synthetic Candidate", "university": "Example University",
        "institution": "Example Institute of Technology", "degree": "Bachelor of Technology",
        "specialization": "Computer Science and Engineering", "registrationNumber": "R-1",
        "graduationYear": "2019",
    }  # fmt: skip
    fields.update(over)
    return doc(E.DEGREE_CERTIFICATE, fields, edu="edu-1")


def run(*docs: DocEvidence, required: tuple[E, ...] = (), **kw: Any) -> EngineResult:
    base: dict[str, Any] = {
        "today": TODAY, "profile": PROFILE, "employments": (EMP,), "educations": (EDU,),
        "documents": docs, "required_types": frozenset(required),
    }  # fmt: skip
    base.update(kw)
    result = evaluate(CaseEvidence(**base))
    _invariants(result)
    return result


def _invariants(r: EngineResult) -> None:
    """Hold for every run: evidence on every finding, outcome consistent, neutral wording."""
    for f in r.findings:
        assert f.evidence, f
        assert f.impact in (Impact.REVIEW_REQUIRED, Impact.INCOMPLETE)
        assert not find_violations(f.title + " " + f.explanation), f.explanation
    assert r.outcome == outcome_for(r.findings)
    assert r.outcome in set(PreliminaryOutcome)
    for s in r.sections:
        assert s.columns[0].key == "candidate"
        for row in s.rows:
            assert len(row.cells) == len(s.columns)


def codes(r: EngineResult) -> list[str]:
    return sorted(f.code.value for f in r.findings)


def section(r: EngineResult, key_prefix: str) -> Any:
    return next(s for s in r.sections if s.key.startswith(key_prefix))


def row(r: EngineResult, key_prefix: str, row_key: str) -> Any:
    return next(x for x in section(r, key_prefix).rows if x.key == row_key)


# --- the example from the specification -------------------------------------------------------


def test_specification_example_matrix() -> None:
    emp = replace(EMP, employee_id=None, start_date=date(2022, 1, 1), end_date=date(2024, 12, 31))
    l1 = letter(designation="QA Engineer", startDate="March 2022", endDate="November 2024",
                employeeId=None, employerName="ABC Technologies Pvt. Ltd.")  # fmt: skip
    uan = doc(E.UAN_EPFO_EVIDENCE, {"maskedUan": "XXXXXXXX1234",
              "establishmentName": "ABC TECHNOLOGIES PRIVATE LIMITED",
              "visibleEmploymentPeriod": "2022-03/2024-11"})  # fmt: skip
    r = run(l1, uan, employments=(emp,), educations=())
    assert row(r, "employment", "employer").result == RowResult.NO_MISMATCH_DETECTED
    assert row(r, "employment", "designation").result == RowResult.REVIEW_REQUIRED
    assert row(r, "employment", "startDate").result == RowResult.REVIEW_REQUIRED
    assert row(r, "employment", "endDate").result == RowResult.REVIEW_REQUIRED
    assert r.outcome == PreliminaryOutcome.REVIEW_REQUIRED
    assert codes(r) == sorted([
        "DESIGNATION_MISMATCH", "EMPLOYMENT_START_DATE_MISMATCH",
        "EMPLOYMENT_END_DATE_MISMATCH", "UAN_PERIOD_MISMATCH", "UAN_PERIOD_MISMATCH",
    ])  # fmt: skip
    cols = [c.label for c in section(r, "employment").columns]
    assert cols == ["Candidate declared", "Experience letter",
                    "Candidate-provided UAN/EPFO evidence"]  # fmt: skip


# --- clean case --------------------------------------------------------------------------------


def test_consistent_case_has_no_mismatch() -> None:
    uan = doc(E.UAN_EPFO_EVIDENCE, {"maskedUan": "XXXX XXXX 1234",
              "establishmentName": "ABC Technologies Pvt Ltd",
              "visibleJoiningPeriod": "Jan 2022", "visibleExitPeriod": "Dec 2024"})  # fmt: skip
    pay = doc(E.PAYSLIP, {"candidateName": "Synthetic Candidate",
              "employerName": "ABC Technologies Pvt Ltd", "employeeId": "ABC77",
              "designation": "Sr. QA Engineer", "payPeriod": "2024-06"})  # fmt: skip
    ident = doc(E.IDENTITY_DOCUMENT, {"candidateName": "Mr. Synthetic Candidate",
                "dateOfBirth": "12/04/1995", "maskedIdNumber": "XXXXXX234X"})  # fmt: skip
    resume = doc(E.RESUME, {"candidateName": "Synthetic Candidate"})
    r = run(letter(), uan, pay, ident, resume, degree(),
            required=(E.EXPERIENCE_LETTER, E.UAN_EPFO_EVIDENCE, E.PAYSLIP,
                      E.IDENTITY_DOCUMENT, E.RESUME, E.DEGREE_CERTIFICATE))  # fmt: skip
    assert r.findings == []
    assert r.outcome == PreliminaryOutcome.NO_MISMATCH_DETECTED
    assert row(r, "employment", "employer").result == RowResult.NO_MISMATCH_DETECTED
    employer_cells = {c.column: c.match for c in row(r, "employment", "employer").cells}
    assert CellMatch.NORMALIZED in employer_cells.values()  # Private Limited -> Pvt Ltd
    assert row(r, "identity", "fullName").result == RowResult.NO_MISMATCH_DETECTED
    assert row(r, "identity", "uan").result == RowResult.NO_MISMATCH_DETECTED
    assert row(r, "employment", "payPeriod").result == RowResult.NO_MISMATCH_DETECTED
    assert row(r, "education", "degree").result == RowResult.NO_MISMATCH_DETECTED
    assert row(r, "education", "specialization").result == RowResult.NO_MISMATCH_DETECTED


def test_no_documents_and_nothing_required_is_no_mismatch() -> None:
    r = run(employments=(), educations=())
    assert r.outcome == PreliminaryOutcome.NO_MISMATCH_DETECTED


# --- each discrepancy code ---------------------------------------------------------------------


def test_missing_document_case_level_is_incomplete() -> None:
    r = run(letter(), required=(E.EXPERIENCE_LETTER, E.PAYSLIP))
    [f] = r.findings
    assert (f.code, f.impact, f.subject_type, f.field_name) == (
        C.MISSING_DOCUMENT,
        Impact.INCOMPLETE,
        SubjectType.CASE,
        "PAYSLIP",
    )
    assert f.evidence[0].source == EvidenceSource.REQUIREMENT
    assert r.outcome == PreliminaryOutcome.INCOMPLETE


def test_missing_document_per_past_employer() -> None:
    emp2 = DeclaredEmployment("emp-2", "Other Co Ltd", "Analyst", date(2025, 1, 15),
                              date(2025, 12, 31))  # fmt: skip
    cur = DeclaredEmployment("emp-3", "Current Co Ltd", "Lead", date(2026, 1, 5))
    r = run(letter(), required=(E.EXPERIENCE_LETTER,), employments=(EMP, emp2, cur))
    missing = [f for f in r.findings if f.code == C.MISSING_DOCUMENT]
    assert [f.subject_id for f in missing] == ["emp-2"]  # not the current employer
    assert {e.source for e in missing[0].evidence} == {
        EvidenceSource.REQUIREMENT,
        EvidenceSource.CANDIDATE_DECLARED,
    }


def test_missing_key_field_is_incomplete_and_marks_row() -> None:
    r = run(letter(designation=None))
    [f] = r.findings
    assert (f.code, f.impact, f.field_name) == (C.MISSING_FIELD, Impact.INCOMPLETE, "designation")
    assert f.evidence[0].source == EvidenceSource.DOCUMENT and f.evidence[0].field_id
    assert row(r, "employment", "designation").result == RowResult.INCOMPLETE
    assert r.outcome == PreliminaryOutcome.INCOMPLETE


def test_missing_optional_field_is_not_a_finding() -> None:
    r = run(letter(employeeId=None, issueDate=None))
    assert r.findings == []


def test_unavailable_field_explanation_mentions_analyst_decision() -> None:
    f = fld("designation", None, status="UNAVAILABLE")
    r = run(doc(E.EXPERIENCE_LETTER, {**{k: v.value for k, v in letter().fields.items()},
                                      "designation": f}, emp="emp-1"))  # fmt: skip
    [finding] = r.findings
    assert "analyst" in finding.explanation


@pytest.mark.parametrize(
    ("quality", "status", "impact"),
    [("UNREADABLE", "COMPLETED", Impact.INCOMPLETE), ("INCOMPLETE", "COMPLETED", Impact.INCOMPLETE),
     ("LOW_QUALITY", "COMPLETED", Impact.REVIEW_REQUIRED),
     ("READABLE", "COMPLETED_WITH_ERRORS", Impact.REVIEW_REQUIRED),
     (None, "FAILED", Impact.INCOMPLETE), (None, None, Impact.INCOMPLETE)],
)  # fmt: skip
def test_low_extraction_confidence_document_level(
    quality: str | None, status: str | None, impact: Impact
) -> None:
    d = doc(E.IDENTITY_DOCUMENT, {"candidateName": "Synthetic Candidate"}, quality=quality,
            analysis_status=status)  # fmt: skip
    r = run(d)
    low = [f for f in r.findings if f.code == C.LOW_EXTRACTION_CONFIDENCE]
    assert len(low) == 1 and low[0].impact == impact
    assert low[0].subject_type == SubjectType.DOCUMENT
    # An unusable document does not also produce MISSING_FIELD noise.
    assert not [f for f in r.findings if f.code == C.MISSING_FIELD]


def test_low_confidence_value_approved_as_is() -> None:
    low = fld("designation", "Senior QA Engineer", conf=0.4)
    r = run(doc(E.EXPERIENCE_LETTER, {**{k: v.value for k, v in letter().fields.items()},
                                      "designation": low}, emp="emp-1"))  # fmt: skip
    [f] = r.findings
    assert (f.code, f.impact, f.field_name) == (
        C.LOW_EXTRACTION_CONFIDENCE,
        Impact.REVIEW_REQUIRED,
        "designation",
    )
    assert row(r, "employment", "designation").result == RowResult.REVIEW_REQUIRED


def test_low_confidence_value_corrected_by_analyst_is_not_flagged() -> None:
    edited = fld("designation", "Senior QA Engineer", status="EDITED", conf=0.4, from_ai=False)
    r = run(doc(E.EXPERIENCE_LETTER, {**{k: v.value for k, v in letter().fields.items()},
                                      "designation": edited}, emp="emp-1"))  # fmt: skip
    assert r.findings == []


@pytest.mark.parametrize(
    ("doc_name", "level_ok", "code"),
    [("Synthetic Candidate", True, None), ("Ms Synthetic Candidate", True, None),
     # An initial or a different word order: a variation of the same name (Zoho Milestone 7).
     ("S. Candidate", False, C.NAME_VARIATION), ("Candidate Synthetic", False, C.NAME_VARIATION),
     ("Another Person", False, C.NAME_MISMATCH)],
)  # fmt: skip
def test_name_mismatch(doc_name: str, level_ok: bool, code: C | None) -> None:
    r = run(doc(E.RESUME, {"candidateName": doc_name}))
    assert (codes(r) == []) is level_ok
    if not level_ok:
        [f] = r.findings
        assert f.code == code and f.subject_type == SubjectType.PROFILE
        assert f.impact == Impact.REVIEW_REQUIRED
        assert [e.source for e in f.evidence] == [EvidenceSource.CANDIDATE_DECLARED,
                                                  EvidenceSource.DOCUMENT]  # fmt: skip


def test_name_matches_declared_other_name() -> None:
    profile = replace(PROFILE, other_names="Synthetic K Candidate")
    r = run(doc(E.RESUME, {"candidateName": "Synthetic K Candidate"}), profile=profile)
    assert r.findings == []
    cell = row(r, "identity", "fullName").cells[1]
    assert cell.match == CellMatch.NORMALIZED and "DECLARED_OTHER_NAME" in cell.mappings


def test_name_mismatch_lists_every_disagreeing_document() -> None:
    r = run(doc(E.RESUME, {"candidateName": "Other Name"}),
            doc(E.IDENTITY_DOCUMENT, {"candidateName": "Other Name"}),
            letter())  # fmt: skip
    [f] = r.findings
    assert f.code == C.NAME_MISMATCH and len(f.evidence) == 3


def test_missing_name_on_identity_document_is_incomplete() -> None:
    r = run(doc(E.IDENTITY_DOCUMENT, {"candidateName": None, "dateOfBirth": "12/04/1995"}))
    assert codes(r) == ["MISSING_FIELD"]


def test_employer_name_mismatch() -> None:
    r = run(letter(employerName="XYZ Solutions Pvt Ltd"))
    [f] = r.findings
    assert f.code == C.EMPLOYER_NAME_MISMATCH and f.field_name == "employer"
    assert "XYZ Solutions" in f.explanation


def test_employer_different_legal_form_is_reviewable() -> None:
    assert codes(run(letter(employerName="ABC Technologies Ltd"))) == ["EMPLOYER_NAME_MISMATCH"]


def test_employee_id_mismatch_and_separator_normalisation() -> None:
    assert codes(run(letter(employeeId="ABC77"))) == []
    assert codes(run(letter(employeeId="ABC-78"))) == ["EMPLOYEE_ID_MISMATCH"]


def test_employee_id_not_declared_compares_documents_with_each_other() -> None:
    emp = replace(EMP, employee_id=None)
    pay = doc(E.PAYSLIP, {"employerName": "ABC Technologies Pvt Ltd", "employeeId": "ABC-99",
                          "payPeriod": "Jun 2024"}, emp="emp-1")  # fmt: skip
    r = run(letter(), pay, employments=(emp,))
    [f] = r.findings
    assert (f.code, f.field_name) == (C.CROSS_DOCUMENT_MISMATCH, "employeeId")
    assert len(f.evidence) == 2 and all(e.source == EvidenceSource.DOCUMENT for e in f.evidence)


def test_designation_seniority_difference_is_reviewable() -> None:
    assert codes(run(letter(designation="QA Engineer"))) == ["DESIGNATION_MISMATCH"]
    assert codes(run(letter(designation="Sr QA Engineer"))) == []


@pytest.mark.parametrize(
    ("start", "expected"),
    [("10-01-2022", []), ("January 2022", []), ("11-01-2022", ["EMPLOYMENT_START_DATE_MISMATCH"]),
     ("March 2022", ["EMPLOYMENT_START_DATE_MISMATCH"])],
)  # fmt: skip
def test_start_date(start: str, expected: list[str]) -> None:
    assert codes(run(letter(startDate=start))) == expected


@pytest.mark.parametrize(
    ("end", "expected"),
    [("20-12-2024", []), ("Dec 2024", []), ("Nov 2024", ["EMPLOYMENT_END_DATE_MISMATCH"])],
)
def test_end_date(end: str, expected: list[str]) -> None:
    assert codes(run(letter(endDate=end))) == expected


def test_current_employer_with_end_date_on_document() -> None:
    cur = replace(EMP, end_date=None)
    r = run(letter(endDate="20-12-2024"), employments=(cur,))
    assert codes(r) == ["EMPLOYMENT_END_DATE_MISMATCH"]
    assert "Present" in r.findings[0].explanation


def test_current_employer_without_end_date_is_not_missing() -> None:
    cur = replace(EMP, end_date=None)
    assert codes(run(letter(endDate=None), employments=(cur,))) == []


def test_employment_gap() -> None:
    later = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 6, 1), None)
    r = run(employments=(EMP, later))
    [f] = r.findings
    assert f.code == C.EMPLOYMENT_GAP and f.subject_id == "emp-2"
    assert {e.entity_id for e in f.evidence} == {"emp-1", "emp-2"}
    assert "not a discrepancy by itself" in f.explanation


def test_short_gap_is_not_flagged() -> None:
    start = date(2024, 12, 20).toordinal() + GAP_THRESHOLD_DAYS + 1
    later = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date.fromordinal(start), None)
    assert codes(run(employments=(EMP, later))) == []


def test_gap_uses_the_latest_end_so_far() -> None:
    long = DeclaredEmployment("emp-0", "Long Co Ltd", "Dev", date(2020, 1, 1), date(2025, 1, 1))
    later = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 2, 1), None)
    r = run(employments=(long, EMP, later))
    assert C.EMPLOYMENT_GAP not in {f.code for f in r.findings}


def test_employment_overlap() -> None:
    other = DeclaredEmployment("emp-2", "Side Co Ltd", "Consultant", date(2024, 6, 1),
                               date(2025, 3, 1))  # fmt: skip
    r = run(employments=(EMP, other))
    [f] = r.findings
    assert f.code == C.EMPLOYMENT_OVERLAP and "overlap by" in f.explanation
    assert len(f.evidence) == 2


def test_back_to_back_employments_do_not_overlap() -> None:
    nxt = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2024, 12, 21), None)
    assert codes(run(employments=(EMP, nxt))) == []


def test_current_employer_overlaps_later_job() -> None:
    cur = replace(EMP, end_date=None)
    nxt = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 1, 1), None)
    assert C.EMPLOYMENT_OVERLAP in {f.code for f in run(employments=(cur, nxt)).findings}


def test_institution_mismatch() -> None:
    assert codes(run(degree(institution="Other Institute of Technology"))) == [
        "INSTITUTION_MISMATCH"
    ]


def test_university_mismatch_uses_institution_code() -> None:
    assert codes(run(degree(university="Other University"))) == ["INSTITUTION_MISMATCH"]


def test_degree_normalised_and_mismatch() -> None:
    assert codes(run(degree(degree="B.Tech"))) == []
    assert codes(run(degree(degree="Bachelor of Technology in Computer Science"))) == []
    assert codes(run(degree(degree="B.E."))) == ["DEGREE_MISMATCH"]


def test_specialization_mismatch() -> None:
    assert codes(run(degree(specialization="Computer Science"))) == ["SPECIALIZATION_MISMATCH"]


def test_graduation_year_mismatch() -> None:
    assert codes(run(degree(graduationYear="2020"))) == ["GRADUATION_YEAR_MISMATCH"]


def test_degree_without_institution_or_university_is_incomplete() -> None:
    r = run(degree(institution=None, university=None))
    assert codes(r) == ["MISSING_FIELD"] and r.findings[0].field_name == "institution"


def test_degree_with_only_university_is_enough() -> None:
    assert codes(run(degree(institution=None))) == []


def test_marksheet_does_not_compare_graduation_year() -> None:
    m = doc(E.MARKSHEET, {"institution": "Example Institute of Technology",
                          "graduationYear": "2017"}, edu="edu-1")  # fmt: skip
    r = run(m)
    assert r.findings == []
    assert row(r, "education", "graduationYear").cells[1].match == CellMatch.NOT_APPLICABLE


def test_uan_employer_mismatch() -> None:
    uan = doc(E.UAN_EPFO_EVIDENCE, {"establishmentName": "XYZ Services Pvt Ltd"})
    r = run(uan)  # single declared employer: associated by default
    assert codes(r) == ["UAN_EMPLOYER_MISMATCH"]


def test_uan_employer_unmatched_with_several_employers() -> None:
    other = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 1, 1), None)
    uan = doc(E.UAN_EPFO_EVIDENCE, {"establishmentName": "XYZ Services Pvt Ltd"})
    r = run(uan, employments=(EMP, other))
    [f] = r.findings
    assert f.code == C.UAN_EMPLOYER_MISMATCH and f.subject_type == SubjectType.DOCUMENT
    assert len(f.evidence) == 3  # the document plus both declared employers


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"visibleJoiningPeriod": "Jan 2022", "visibleExitPeriod": "Dec 2024"}, []),
        ({"visibleEmploymentPeriod": "2022-01/2024-12"}, []),
        ({"visibleJoiningPeriod": "Apr 2022"}, ["UAN_PERIOD_MISMATCH"]),
        ({"visibleEmploymentPeriod": "2022-01/2024-08"}, ["UAN_PERIOD_MISMATCH"]),
        ({"visibleEmploymentPeriod": "2022-01/present"}, ["UAN_PERIOD_MISMATCH"]),
    ],
)
def test_uan_period(fields: dict[str, str], expected: list[str]) -> None:
    uan = doc(E.UAN_EPFO_EVIDENCE, {"establishmentName": "ABC Technologies Pvt Ltd", **fields})
    assert codes(run(uan)) == expected


def test_uan_period_present_matches_current_employer() -> None:
    cur = replace(EMP, end_date=None)
    uan = doc(E.UAN_EPFO_EVIDENCE, {"establishmentName": "ABC Technologies Pvt Ltd",
                                    "visibleEmploymentPeriod": "2022-01/present"})  # fmt: skip
    assert codes(run(uan, employments=(cur,))) == []


def test_uan_number_last_four_differs() -> None:
    uan = doc(E.UAN_EPFO_EVIDENCE, {"maskedUan": "XXXXXXXX9999",
                                    "establishmentName": "ABC Technologies Pvt Ltd"})  # fmt: skip
    r = run(uan)
    assert codes(r) == ["CROSS_DOCUMENT_MISMATCH"] and r.findings[0].field_name == "uan"
    assert "1234" not in str(r.matrix()).replace("XXXXXXXX1234", "")  # only masked values


def test_payslip_outside_employment_period() -> None:
    pay = doc(E.PAYSLIP, {"employerName": "ABC Technologies Pvt Ltd", "payPeriod": "Mar 2025"},
              emp="emp-1")  # fmt: skip
    r = run(pay)
    [f] = r.findings
    assert (f.code, f.field_name) == (C.CROSS_DOCUMENT_MISMATCH, "payPeriod")
    assert row(r, "employment", "payPeriod").result == RowResult.REVIEW_REQUIRED


def test_document_type_differs_from_upload_type() -> None:
    d = doc(E.PAYSLIP, {"employerName": "ABC Technologies Pvt Ltd", "payPeriod": "Jun 2024"},
            emp="emp-1", classified_type="RESUME")  # fmt: skip
    r = run(d)
    assert [f.code for f in r.findings] == [C.CROSS_DOCUMENT_MISMATCH]
    assert r.findings[0].subject_type == SubjectType.DOCUMENT


def test_dob_mismatch_on_identity_document() -> None:
    d = doc(E.IDENTITY_DOCUMENT, {"candidateName": "Synthetic Candidate",
                                  "dateOfBirth": "13/04/1995"})  # fmt: skip
    r = run(d)
    assert codes(r) == ["CROSS_DOCUMENT_MISMATCH"] and r.findings[0].field_name == "dateOfBirth"


# --- association ---------------------------------------------------------------------------------


def test_unlinked_document_associated_by_employer_name() -> None:
    other = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 1, 1), None)
    unlinked = replace(letter(), employment_id=None)
    r = run(unlinked, employments=(EMP, other))
    assert r.findings == []
    assert len(section(r, "employment:emp-1").columns) == 2
    assert len(section(r, "employment:emp-2").columns) == 1


def test_unlinked_document_not_matching_any_employer() -> None:
    other = DeclaredEmployment("emp-2", "Next Co Ltd", "Lead", date(2025, 1, 1), None)
    stray = replace(letter(employerName="Unknown Ltd"), employment_id=None)
    r = run(stray, employments=(EMP, other))
    [f] = r.findings
    assert f.code == C.CROSS_DOCUMENT_MISMATCH and f.subject_type == SubjectType.DOCUMENT


def test_employment_documents_without_declared_employment() -> None:
    r = run(letter(), employments=())
    [f] = r.findings
    assert f.code == C.CROSS_DOCUMENT_MISMATCH and len(f.evidence) == 1


def test_unlinked_degree_without_match() -> None:
    other = DeclaredEducation("edu-2", "Another College", "B.Sc", 2015)
    stray = replace(degree(institution="Unrelated College", university="Unrelated University"),
                    education_id=None)  # fmt: skip
    r = run(stray, educations=(EDU, other))
    assert [f.code for f in r.findings] == [C.CROSS_DOCUMENT_MISMATCH]


def test_duplicate_document_types_get_numbered_columns() -> None:
    r = run(letter(), letter())
    labels = [c.label for c in section(r, "employment").columns]
    assert labels == ["Candidate declared", "Experience letter (1)", "Experience letter (2)"]


# --- outcome precedence and invariants -------------------------------------------------------


def _finding(impact: Impact) -> Finding:
    ref = EvidenceRef(EvidenceSource.DOCUMENT, "x")
    return Finding(C.CROSS_DOCUMENT_MISMATCH, impact, SubjectType.CASE, None, None, "e", (ref,),
                   "r")  # fmt: skip


def test_outcome_precedence() -> None:
    assert outcome_for([]) == PreliminaryOutcome.NO_MISMATCH_DETECTED
    assert outcome_for([_finding(Impact.REVIEW_REQUIRED)]) == PreliminaryOutcome.REVIEW_REQUIRED
    assert (
        outcome_for([_finding(Impact.REVIEW_REQUIRED), _finding(Impact.INCOMPLETE)])
        == PreliminaryOutcome.INCOMPLETE
    )


def test_incomplete_wins_over_mismatch() -> None:
    r = run(letter(designation="QA Engineer"), required=(E.PAYSLIP, E.EXPERIENCE_LETTER))
    assert r.outcome == PreliminaryOutcome.INCOMPLETE


def test_finding_requires_evidence() -> None:
    with pytest.raises(ValueError, match="evidence"):
        Finding(C.NAME_MISMATCH, Impact.REVIEW_REQUIRED, SubjectType.PROFILE, None, None, "x",
                (), "r")  # fmt: skip


def test_every_code_has_a_neutral_title() -> None:
    assert set(TITLES) == set(DiscrepancyCode)
    for title in TITLES.values():
        assert not find_violations(title)


def test_codes_match_specification() -> None:
    assert {c.value for c in DiscrepancyCode} == {
        "MISSING_DOCUMENT", "MISSING_FIELD", "LOW_EXTRACTION_CONFIDENCE", "NAME_MISMATCH",
        "EMPLOYER_NAME_MISMATCH", "EMPLOYEE_ID_MISMATCH", "DESIGNATION_MISMATCH",
        "EMPLOYMENT_START_DATE_MISMATCH", "EMPLOYMENT_END_DATE_MISMATCH", "EMPLOYMENT_GAP",
        "EMPLOYMENT_OVERLAP", "INSTITUTION_MISMATCH", "DEGREE_MISMATCH",
        "SPECIALIZATION_MISMATCH", "GRADUATION_YEAR_MISMATCH", "UAN_EMPLOYER_MISMATCH",
        "UAN_PERIOD_MISMATCH", "CROSS_DOCUMENT_MISMATCH",
        "NAME_VARIATION",  # Zoho Milestone 7: initial / word-order differences
    }  # fmt: skip


def test_deterministic() -> None:
    docs = (letter(designation="QA Engineer"), degree(graduationYear="2020"),
            doc(E.RESUME, {"candidateName": "Other"}))  # fmt: skip
    a = evaluate(CaseEvidence(TODAY, PROFILE, (EMP,), (EDU,), docs, frozenset()))
    b = evaluate(CaseEvidence(TODAY, PROFILE, (EMP,), (EDU,), docs, frozenset()))
    assert a.matrix() == b.matrix()
    assert [(f.code, f.explanation, f.evidence) for f in a.findings] == [
        (f.code, f.explanation, f.evidence) for f in b.findings
    ]


def test_document_evidence_reference_points_to_the_field() -> None:
    r = run(letter(designation="QA Engineer"))
    [f] = r.findings
    d = next(e for e in f.evidence if e.source == EvidenceSource.DOCUMENT)
    assert d.document_id and d.field_id and d.page == 1 and d.evidence_text
    assert d.document_type == "EXPERIENCE_LETTER" and d.review_status == "APPROVED"


def test_matrix_is_json_serialisable() -> None:
    import json

    r = run(letter(designation="QA Engineer"), degree())
    data = json.loads(json.dumps(r.matrix()))
    assert data[0]["rows"][0]["cells"][0]["match"] == "BASELINE"
    assert r.summary()["by_code"] == {"DESIGNATION_MISMATCH": 1}


def test_summary_counts() -> None:
    r = run(letter(designation=None, startDate="March 2022"))
    s = r.summary()
    assert s == {"findings": 2, "incomplete": 1, "review_required": 1,
                 "by_code": {"EMPLOYMENT_START_DATE_MISMATCH": 1, "MISSING_FIELD": 1}}  # fmt: skip
