"""Zoho Milestone 7: resumes in the preliminary comparison, and NAME_VARIATION.

Uses the helpers of the rule tests. Every run also checks the engine invariants there (evidence
on every finding, neutral wording, outcome consistency)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from tests.unit.test_discrepancy_rules import (
    EDU,
    EMP,
    PROFILE,
    C,
    codes,
    degree,
    doc,
    fld,
    letter,
    row,
    run,
    section,
)
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.discrepancies.rules import (
    RULESET_VERSION,
    CellMatch,
    DeclaredEmployment,
    Impact,
    RowResult,
    is_name_variation,
)

RESUME_CONF = 0.65


def resume(**fields: str | None) -> object:
    base: dict[str, str | None] = {
        "candidateName": "Synthetic Candidate", "dateOfBirth": None,
        "employerName": "ABC Technologies Pvt Ltd", "designation": "Senior QA Engineer",
        "startDate": "Jan 2022", "endDate": "Dec 2024", "degree": "B.Tech",
        "university": None, "institution": "Example Institute of Technology",
        "graduationYear": "2019",
    }  # fmt: skip
    base.update(fields)
    return doc(E.RESUME, {k: fld(k, v, conf=RESUME_CONF) for k, v in base.items()})


def test_ruleset_version_records_the_change() -> None:
    assert RULESET_VERSION == "prelim-rules-v2"


def test_a_consistent_resume_adds_columns_and_no_findings() -> None:
    r = run(letter(), degree(), resume())
    assert r.findings == [] and r.outcome == PreliminaryOutcome.NO_MISMATCH_DETECTED
    emp = section(r, "employment:")
    assert [c.label for c in emp.columns] == ["Candidate declared", "Experience letter", "Resume"]
    start = row(r, "employment:", "startDate")
    # Month-level resume dates match a declared day at month precision.
    assert (
        start.cells[2].match == CellMatch.NORMALIZED
        and start.result == RowResult.NO_MISMATCH_DETECTED
    )
    assert row(r, "education:", "graduationYear").cells[-1].match == CellMatch.EXACT


def test_specification_example_employment_start_differs_on_the_resume() -> None:
    # Candidate: Jan 2022 start; resume: Mar 2022 -> start-date discrepancy, REVIEW_REQUIRED.
    r = run(letter(), resume(startDate="Mar 2022"))
    [f] = r.findings
    assert f.code == C.EMPLOYMENT_START_DATE_MISMATCH and f.impact == Impact.REVIEW_REQUIRED
    assert f.explanation == "Candidate declared “2022-01-10”; Resume shows “Mar 2022”."
    assert r.outcome == PreliminaryOutcome.REVIEW_REQUIRED
    assert {e.document_type for e in f.evidence if e.document_type} == {"RESUME"}


def test_specification_example_graduation_year_differs_on_the_resume() -> None:
    r = run(degree(), resume(graduationYear="2020"))
    assert codes(r) == ["GRADUATION_YEAR_MISMATCH"]
    assert "Resume shows “2020”" in r.findings[0].explanation


def test_designation_and_employer_differences_on_the_resume() -> None:
    r = run(letter(), resume(designation="QA Lead"))
    assert codes(r) == ["DESIGNATION_MISMATCH"]
    two = (EMP, DeclaredEmployment("emp-2", "Northwind Analytics Pvt Ltd", "QA Engineer",
                                   date(2019, 7, 1), date(2021, 12, 31)))  # fmt: skip
    r = run(resume(employerName="Contoso Solutions"), employments=two)
    # The resume's most recent employer is not one the candidate declared.
    [f] = [x for x in r.findings if x.rule_id == "EMP.ASSOCIATION.v1"]
    assert f.code == C.CROSS_DOCUMENT_MISMATCH and "could not be matched" in f.explanation


def test_a_resume_never_makes_a_case_incomplete() -> None:
    # Nothing structured on the resume: it takes part in no employment / education row and
    # creates no MISSING_FIELD finding.
    bare = resume(employerName=None, designation=None, startDate=None, endDate=None,
                  degree=None, institution=None, graduationYear=None)  # fmt: skip
    r = run(letter(), degree(), bare)
    assert r.findings == []
    assert [c.label for c in section(r, "employment:").columns][-1] == "Experience letter"
    # A resume naming no institution/university is not placed with a qualification at all,
    # and never causes a MISSING_FIELD (unlike a certificate).
    r = run(degree(), resume(institution=None))
    assert all(f.impact != Impact.INCOMPLETE for f in r.findings)
    assert [c.label for c in section(r, "education:").columns][-1] == "Degree certificate"
    # Placed by name, a resume joins only the rows it states.
    r = run(degree(), resume(degree=None))
    assert row(r, "education:", "degree").cells[-1].match == CellMatch.NOT_APPLICABLE
    assert row(r, "education:", "institution").cells[-1].match == CellMatch.EXACT


def test_a_resume_date_of_birth_is_compared_only_when_stated() -> None:
    assert codes(run(resume(dateOfBirth="12/04/1996"))) == ["CROSS_DOCUMENT_MISMATCH"]
    r = run(resume())
    assert all(x.key != "dateOfBirth" for x in section(r, "identity").rows)


def test_name_variation_is_flagged_for_review_not_as_a_mismatch() -> None:
    r = run(letter(candidateName="Synthetic C Candidate"))
    [f] = r.findings
    assert f.code == C.NAME_VARIATION and f.impact == Impact.REVIEW_REQUIRED
    assert f.title == "Name appears in a different form"
    r = run(letter(candidateName="Other Person"))
    assert codes(r) == ["NAME_MISMATCH"]
    # A declared "other name" still matches outright (existing behaviour).
    r = run(letter(candidateName="Synthetic Candidate"),
            profile=replace(PROFILE, other_names="Synth Candidate"))  # fmt: skip
    assert r.findings == []


def test_name_variation_rules() -> None:
    assert is_name_variation("Priya Sharma", "Priya S Sharma")
    assert is_name_variation("Priya Sharma", "P Sharma")
    assert is_name_variation("Priya Sharma", "Sharma Priya")
    assert not is_name_variation("Priya Sharma", "Priya Kumari Sharma")  # extra full word
    assert not is_name_variation("Priya Sharma", "Riya Sharma")
    assert not is_name_variation("Priya Sharma", "Sharma")
    assert not is_name_variation("Priya Sharma", "PRIYA SHARMA")  # identical: not a finding


def test_existing_education_rules_are_unchanged() -> None:
    assert codes(run(degree(graduationYear="2020"))) == ["GRADUATION_YEAR_MISMATCH"]
    assert EDU.graduation_year == 2019
