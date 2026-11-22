"""Comparison normalisation: approved mappings only, no fuzzy matching."""

from __future__ import annotations

from datetime import date

import pytest

from verifyai.modules.discrepancies.normalization import (
    Mapping,
    MatchLevel,
    PartialDate,
    basic,
    canonical_org,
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

EXACT, NORM, MISS = MatchLevel.EXACT, MatchLevel.NORMALIZED, MatchLevel.MISMATCH


# --- basic: case, whitespace, punctuation -------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  abc   technologies ", "ABC TECHNOLOGIES"),
        ("ABC\tTechnologies\n", "ABC TECHNOLOGIES"),
        ("A.B.C. Tech-nologies", "A B C TECH NOLOGIES"),
        ("R&D Labs", "R AND D LABS"),
        ("".join(chr(ord(c) + 0xFEE0) for c in "Full"), "FULL"),  # fullwidth, NFKC
        ("snake_case", "SNAKE CASE"),
        ("", ""),
        (None, ""),
    ],
)
def test_basic_normalisation(raw: str | None, expected: str) -> None:
    assert basic(raw) == expected


def test_compare_text_case_whitespace_punctuation_is_exact() -> None:
    assert compare_text("Pune, India", "pune   INDIA").level == EXACT
    assert compare_text("Pune", "Mumbai").level == MISS


# --- organisations ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("ABC Technologies Pvt Ltd", "ABC Technologies Private Limited", NORM),
        ("ABC Technologies Pvt. Ltd.", "abc technologies pvt ltd", EXACT),
        ("ABC Technologies Private Ltd", "ABC Technologies Pvt Limited", NORM),
        ("ABC Technologies Pvt Ltd", "ABC Technologies", NORM),  # suffix omitted: possible match
        ("ABC Technologies Limited", "ABC Technologies Ltd", NORM),
        ("ABC Systems LLP", "ABC Systems Limited Liability Partnership", NORM),
        ("ABC Corp", "ABC Corporation", NORM),
        ("ABC Inc.", "ABC Incorporated", NORM),
        ("ABC & Co", "ABC and Company", NORM),
        ("M/s ABC Technologies Pvt Ltd", "ABC Technologies Pvt Ltd", NORM),
        ("The ABC Group", "ABC Group", NORM),
        ("ABC Intl Pvt Ltd", "ABC International Pvt Ltd", NORM),
        # Different legal forms stay reviewable.
        ("ABC Technologies Pvt Ltd", "ABC Technologies Ltd", MISS),
        ("ABC Technologies Ltd", "ABC Technologies Inc", MISS),
        # Different names are never matched.
        ("ABC Technologies Pvt Ltd", "ABD Technologies Pvt Ltd", MISS),
        ("ABC Tech Pvt Ltd", "ABC Technologies Pvt Ltd", MISS),
        ("ABC Technologies", "ABC Technology Services", MISS),
        ("Pvt Ltd", "Ltd", MISS),
    ],
)
def test_compare_org(a: str, b: str, level: MatchLevel) -> None:
    assert compare_org(a, b).level == level
    assert compare_org(b, a).level == level  # symmetric


def test_org_normalized_match_records_the_mapping() -> None:
    c = compare_org("ABC Technologies Pvt Ltd", "ABC Technologies Private Limited")
    assert Mapping.COMPANY_SUFFIX in c.mappings
    assert c.left == c.right == "ABC TECHNOLOGIES PVT LTD"
    assert canonical_org("ABC Technologies Private Limited") == "ABC TECHNOLOGIES PVT LTD"


def test_org_suffix_only_on_word_boundary() -> None:
    # "Co" inside a word is not a suffix.
    assert compare_org("Disco", "Dis Company").level == MISS


# --- degrees ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("B.Tech", "Bachelor of Technology", NORM),
        ("BTech", "B. Tech.", NORM),
        ("B.E.", "Bachelor of Engineering", NORM),
        ("M.Tech", "Master of Technology", NORM),
        ("MBA", "Master of Business Administration", NORM),
        ("B.Sc", "Bachelor of Science", NORM),
        ("B.Com", "Bachelor of Commerce", NORM),
        ("MCA", "Master of Computer Applications", NORM),
        ("Ph.D", "Doctor of Philosophy", NORM),
        ("B.Tech", "Bachelor of Technology in Computer Science", NORM),
        ("B.Tech (CSE)", "Bachelor of Technology", NORM),
        ("bachelor of technology", "Bachelor of Technology", EXACT),
        # Different degrees stay reviewable.
        ("B.Tech", "B.E.", MISS),
        ("B.Tech", "M.Tech", MISS),
        ("B.Sc", "M.Sc", MISS),
        ("Bachelor of Technology", "Bachelor of Science", MISS),
        ("Diploma in Engineering", "B.E.", MISS),
    ],
)
def test_compare_degree(a: str, b: str, level: MatchLevel) -> None:
    assert compare_degree(a, b).level == level
    assert compare_degree(b, a).level == level


def test_degree_mapping_recorded() -> None:
    c = compare_degree("B.Tech", "Bachelor of Technology")
    assert Mapping.DEGREE_ABBREVIATION in c.mappings
    q = compare_degree("B.Tech", "Bachelor of Technology in Computer Science")
    assert Mapping.DEGREE_QUALIFIER in q.mappings


# --- specialisations -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("CSE", "Computer Science and Engineering", NORM),
        ("CSE", "Computer Science & Engineering", NORM),
        ("CS", "Computer Science", NORM),
        ("IT", "Information Technology", NORM),
        ("ECE", "Electronics and Communication Engineering", NORM),
        ("Computer Science", "computer science", EXACT),
        ("Computer Science", "Computer Science and Engineering", MISS),
        ("CS", "CSE", MISS),
        ("Mechanical Engineering", "Civil Engineering", MISS),
    ],
)
def test_compare_specialization(a: str, b: str, level: MatchLevel) -> None:
    assert compare_specialization(a, b).level == level


# --- designations -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("Senior QA Engineer", "senior qa engineer", EXACT),
        ("Sr. QA Engineer", "Senior QA Engineer", NORM),
        ("Jr Developer", "Junior Developer", NORM),
        ("Asst. Mgr", "Assistant Manager", NORM),
        ("SW Engr", "Software Engineer", NORM),
        # Seniority or role differences always stay reviewable.
        ("Senior QA Engineer", "QA Engineer", MISS),
        ("QA Engineer", "QA Lead", MISS),
        ("Software Engineer", "Senior Software Engineer", MISS),
        ("Engineer", "Engineer II", MISS),
        ("Manager", "Assistant Manager", MISS),
    ],
)
def test_compare_designation(a: str, b: str, level: MatchLevel) -> None:
    assert compare_designation(a, b).level == level
    assert compare_designation(b, a).level == level


# --- names ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("Synthetic Candidate", "SYNTHETIC  CANDIDATE", EXACT),
        ("Synthetic Candidate", "Mr. Synthetic Candidate", NORM),
        ("Synthetic Candidate", "Dr Synthetic Candidate", NORM),
        ("Synthetic Candidate", "Shri Synthetic Candidate", NORM),
        ("Synthetic O'Candidate", "Synthetic O Candidate", EXACT),
        # No initials expansion, re-ordering or similarity matching.
        ("Synthetic Candidate", "S. Candidate", MISS),
        ("Synthetic Candidate", "Candidate Synthetic", MISS),
        ("Synthetic Candidate", "Synthetik Candidate", MISS),
        ("Synthetic Candidate", "Synthetic Middle Candidate", MISS),
    ],
)
def test_compare_name(a: str, b: str, level: MatchLevel) -> None:
    assert compare_name(a, b).level == level


# --- identifiers ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("EX-1001", "ex-1001", EXACT),
        ("EX-1001", "EX1001", NORM),
        ("EX/1001", "EX 1001", EXACT),  # punctuation only
        ("EX-1001", "EX-1002", MISS),
        ("EX-1001", "EX-10010", MISS),
    ],
)
def test_compare_identifier(a: str, b: str, level: MatchLevel) -> None:
    assert compare_identifier(a, b).level == level


def test_compare_masked_uses_last_four_only() -> None:
    assert compare_masked("XXXXXXXX1234", "XXXX XXXX 1234").level == EXACT
    assert compare_masked("XXXXXXXX1234", "XXXXXXXX9999").level == MISS
    assert compare_masked(None, "XXXXXXXX1234").level == MISS


# --- dates --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2022-01-10", PartialDate(2022, 1, 10)),
        ("2022-01", PartialDate(2022, 1)),
        ("10-01-2022", PartialDate(2022, 1, 10)),  # day-first
        ("10/01/2022", PartialDate(2022, 1, 10)),
        ("Jan 2022", PartialDate(2022, 1)),
        ("January 2022", PartialDate(2022, 1)),
        ("10th January 2022", PartialDate(2022, 1, 10)),
        ("January 10, 2022", PartialDate(2022, 1, 10)),
        (date(2022, 1, 10), PartialDate(2022, 1, 10)),
        ("not a date", None),
        ("31-02-2022", None),
        (None, None),
    ],
)
def test_partial_date_parse(value: object, expected: PartialDate | None) -> None:
    assert PartialDate.parse(value) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("2022-01-10", "2022-01-10", EXACT),
        (date(2022, 1, 10), "10-01-2022", NORM),  # same date, different format
        ("2022-01-10", "Jan 2022", NORM),  # month precision
        ("2022-01-31", "January 2022", NORM),
        ("2022-01-10", "Mar 2022", MISS),
        ("2022-01-10", "2022-01-11", MISS),  # no day tolerance
        ("2022-01-10", "Jan 2023", MISS),
        ("2022-01-10", "garbage", MISS),
    ],
)
def test_compare_dates(a: object, b: object, level: MatchLevel) -> None:
    assert compare_dates(a, b).level == level  # type: ignore[arg-type]


def test_month_precision_mapping_recorded() -> None:
    assert Mapping.DATE_MONTH_PRECISION in compare_dates("2022-01-10", "Jan 2022").mappings


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2019-07/2023-06", (PartialDate(2019, 7), PartialDate(2023, 6), False)),
        ("2019-07-01/present", (PartialDate(2019, 7, 1), None, True)),
        ("2023-06", (PartialDate(2023, 6), PartialDate(2023, 6), False)),
        (None, (None, None, False)),
    ],
)
def test_parse_period(value: str | None, expected: tuple[object, object, bool]) -> None:
    assert parse_period(value) == expected


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [(2019, "2019", EXACT), (2019, "Year of Passing: 2019", EXACT), (2019, 2020, MISS),
     (2019, None, MISS)],
)  # fmt: skip
def test_compare_year(a: object, b: object, level: MatchLevel) -> None:
    assert compare_year(a, b).level == level  # type: ignore[arg-type]
