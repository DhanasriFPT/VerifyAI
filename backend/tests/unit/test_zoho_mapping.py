"""Zoho People -> VerifyAI field mapping (pure functions; synthetic records)."""

from __future__ import annotations

from datetime import date

import pytest

from tests.zoho_fake import synthetic_employee
from verifyai.modules.integrations import mapping as m


def _page(*rows: dict[str, object]) -> list[object]:
    return [{str(r["Zoho_ID"]): [r]} for r in rows]


def test_default_mapping_reads_the_documented_sample_fields() -> None:
    ((rid, row),) = m.flatten_records(_page(synthetic_employee(1)))
    e = m.map_record(rid, row, m.DEFAULT_FIELDS, m.DEFAULT_DATE_FORMAT)
    assert rid == "900001"
    assert (e.external_employee_id, e.full_name, e.email) == (
        "ZP-1001",
        "Synthetic Employee 1",
        "synthetic.employee1@example.com",
    )
    assert (e.department, e.designation, e.joining_date) == (
        "Engineering",
        "Software Engineer",
        date(2021, 1, 15),
    )
    assert e.employment_status == "Active" and e.ready and e.issues == []


def test_full_name_field_wins_over_first_and_last() -> None:
    row = synthetic_employee(2, DisplayName="Priya S Sharma")
    fields = {**m.DEFAULT_FIELDS, "full_name": "DisplayName"}
    assert m.map_record("1", row, fields, m.DEFAULT_DATE_FORMAT).full_name == "Priya S Sharma"


@pytest.mark.parametrize(
    ("over", "issue"),
    [
        ({"EmailID": ""}, "Email is missing."),
        ({"EmailID": "not-an-email"}, "Email is not a valid address."),
        ({"EmployeeID": None}, "Zoho employee ID is missing."),
        ({"FirstName": "", "LastName": ""}, "Name is missing."),
    ],
)
def test_rows_that_cannot_be_imported_are_flagged(over: dict[str, object], issue: str) -> None:
    e = m.map_record("1", synthetic_employee(3, **over), m.DEFAULT_FIELDS, m.DEFAULT_DATE_FORMAT)
    assert issue in e.issues and not e.ready


def test_an_unparseable_date_is_left_empty_without_blocking() -> None:
    e = m.map_record(
        "1", synthetic_employee(4, Dateofjoining="Jan 15th"), m.DEFAULT_FIELDS, "dd-MMM-yyyy"
    )
    assert e.joining_date is None and e.ready
    assert e.issues == ["Joining date is not in the dd-MMM-yyyy format; it will be left empty."]


@pytest.mark.parametrize(
    ("fmt", "value", "expected"),
    [
        ("dd-MMM-yyyy", "05-Mar-2021", date(2021, 3, 5)),
        ("dd/MM/yyyy", "05/03/2021", date(2021, 3, 5)),
        ("MM/dd/yyyy", "03/05/2021", date(2021, 3, 5)),
        ("dd/MM/yyyy", "2021-03-05", date(2021, 3, 5)),  # ISO is always accepted
        ("dd/MM/yyyy", "03/25/2021", None),  # not guessed as MM/dd
    ],
)
def test_dates_follow_the_configured_format(fmt: str, value: str, expected: date | None) -> None:
    assert m.parse_date(value, fmt) == expected


def test_emails_are_normalised_and_values_trimmed() -> None:
    row = synthetic_employee(5, EmailID="  Synthetic.Five@Example.COM ", Department="  R&D   Team ")
    e = m.map_record("1", row, m.DEFAULT_FIELDS, m.DEFAULT_DATE_FORMAT)
    assert e.email == "synthetic.five@example.com" and e.department == "R&D Team"


def test_nested_values_are_ignored_and_field_names_are_listed_without_values() -> None:
    records = m.flatten_records(_page(synthetic_employee(6)))
    names = m.field_names(records)
    assert "EmployeeID" in names and "Dateofjoining" in names
    assert "tabularSections" not in names  # nested structure, not a mappable field
    assert all("synthetic" not in n.lower() for n in names)


def test_flat_records_are_accepted_too() -> None:
    assert m.flatten_records([{"EmployeeID": "A", "EmailID": "a@example.com"}]) == [
        (None, {"EmployeeID": "A", "EmailID": "a@example.com"})
    ]
    assert m.flatten_records(["junk", 3]) == []


@pytest.mark.parametrize(
    ("fields", "fmt", "message"),
    [
        ({"email": "EmailID", "first_name": "FirstName"}, "dd-MMM-yyyy", "Zoho employee ID"),
        ({"external_employee_id": "EmployeeID", "first_name": "F"}, "dd-MMM-yyyy", "Email"),
        ({"external_employee_id": "E", "email": "M"}, "dd-MMM-yyyy", "full name or the first"),
        ({**m.DEFAULT_FIELDS, "salary": "Pay"}, "dd-MMM-yyyy", "Unknown VerifyAI field"),
        ({**m.DEFAULT_FIELDS, "email": "Email<script>"}, "dd-MMM-yyyy", "may contain only"),
        (m.DEFAULT_FIELDS, "yyyy/dd/MM", "supported date format"),
    ],
)
def test_invalid_mappings_are_refused(fields: dict[str, str], fmt: str, message: str) -> None:
    with pytest.raises(m.MappingError, match=message):
        m.validate_mapping(fields, fmt)


def test_blank_mappings_are_dropped() -> None:
    clean = m.validate_mapping({**m.DEFAULT_FIELDS, "location": "  ", "phone": ""}, "dd-MMM-yyyy")
    assert "location" not in clean and "phone" not in clean
