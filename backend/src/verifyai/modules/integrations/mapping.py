"""Zoho People -> VerifyAI candidate field mapping (deterministic; nothing is inferred).

Zoho People field names differ between organisations (custom forms, renamed fields), so the
mapping is configuration, not code. ``DEFAULT_FIELDS`` are only suggestions based on Zoho's
documented sample employee record; administrators confirm or change them, and the preview shows
which mapped fields Zoho did not return.

A Zoho ``getRecords`` page looks like ``[{"<recordId>": [{...fields...}]}, ...]``. Only plain
scalar values are read; nested structures (tabular sections) are ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from email_validator import EmailNotValidError, validate_email


@dataclass(frozen=True)
class Target:
    key: str
    label: str
    required: bool = False
    help: str = ""


# VerifyAI candidate fields that can be filled from Zoho People (in display order).
TARGETS: tuple[Target, ...] = (
    Target("external_employee_id", "Zoho employee ID", True, "Unique employee identifier in Zoho."),
    Target("first_name", "First name", help="Combined with the last name as the full name."),
    Target("last_name", "Last name"),
    Target("full_name", "Full name", help="Optional: used instead of first + last name."),
    Target("email", "Email", True, "Used to invite the candidate; must be unique."),
    Target("phone", "Phone"),
    Target("department", "Department"),
    Target("designation", "Designation", help="Stored as the candidate's position."),
    Target("joining_date", "Joining date", help="Stored as the expected joining date."),
    Target("location", "Location"),
    Target("employment_status", "Employment status", help="Shown in the preview only."),
)
TARGET_KEYS = frozenset(t.key for t in TARGETS)

# Suggestions from Zoho's documented sample record and common default form fields.
DEFAULT_FIELDS: dict[str, str] = {
    "external_employee_id": "EmployeeID",
    "first_name": "FirstName",
    "last_name": "LastName",
    "email": "EmailID",
    "phone": "Mobile",
    "department": "Department",
    "designation": "Designation",
    "joining_date": "Dateofjoining",
    "employment_status": "Employeestatus",
}
DEFAULT_DATE_FORMAT = "dd-MMM-yyyy"

# Zoho-style date formats an administrator can choose -> strptime patterns.
DATE_FORMATS: dict[str, str] = {
    "dd-MMM-yyyy": "%d-%b-%Y",
    "dd/MM/yyyy": "%d/%m/%Y",
    "MM/dd/yyyy": "%m/%d/%Y",
    "dd-MM-yyyy": "%d-%m-%Y",
    "yyyy-MM-dd": "%Y-%m-%d",
    "dd.MM.yyyy": "%d.%m.%Y",
}
SOURCE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_. \-]{0,99}")
MAX_TEXT = {"full_name": 200, "email": 320, "phone": 32, "department": 120, "designation": 120,
            "location": 120, "external_employee_id": 64, "employment_status": 60}  # fmt: skip


class MappingError(ValueError):
    pass


def validate_mapping(fields: dict[str, str], date_format: str) -> dict[str, str]:
    """Clean and check a mapping; raises MappingError with a user-facing message."""
    unknown = set(fields) - TARGET_KEYS
    if unknown:
        raise MappingError(f"Unknown VerifyAI field: {sorted(unknown)[0]}.")
    clean: dict[str, str] = {}
    for key, value in fields.items():
        name = (value or "").strip()
        if not name:
            continue
        if not SOURCE_NAME.fullmatch(name):
            raise MappingError(
                f"The Zoho field name for {key} may contain only letters, digits, spaces, "
                "dots, dashes and underscores (up to 100 characters)."
            )
        clean[key] = name
    for t in TARGETS:
        if t.required and t.key not in clean:
            raise MappingError(f"{t.label} must be mapped to a Zoho field.")
    if "full_name" not in clean and "first_name" not in clean:
        raise MappingError("Map either the full name or the first name.")
    if date_format not in DATE_FORMATS:
        raise MappingError("Choose a supported date format.")
    return clean


def flatten_records(page: list[Any]) -> list[tuple[str | None, dict[str, Any]]]:
    """``[(zoho_record_id, fields), ...]`` from a Zoho getRecords result page."""
    out: list[tuple[str | None, dict[str, Any]]] = []
    for item in page:
        if not isinstance(item, dict):
            continue
        if len(item) == 1:
            ((rid, value),) = item.items()
            rows = value if isinstance(value, list) else [value]
            for row in rows:
                if isinstance(row, dict):
                    out.append((str(rid), row))
            if rows:
                continue
        out.append((None, item))  # already a flat record
    return out


def field_names(records: list[tuple[str | None, dict[str, Any]]]) -> list[str]:
    """Scalar field names seen in the records (names only - never values)."""
    names: set[str] = set()
    for _, row in records:
        names.update(k for k, v in row.items() if _scalar(v) is not None and isinstance(k, str))
    return sorted(names, key=str.lower)


def _scalar(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | str):
        # Control characters (e.g. NUL, which PostgreSQL cannot store) are dropped.
        clean = "".join(c for c in str(value) if c.isprintable() or c.isspace())
        text = " ".join(clean.split())
        return text or None
    return None


def parse_date(value: str, date_format: str) -> date | None:
    # The configured format, and ISO dates (unambiguous). Nothing else is guessed.
    for pattern in (DATE_FORMATS[date_format], "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    return None


@dataclass
class MappedEmployee:
    zoho_record_id: str | None
    external_employee_id: str | None
    full_name: str | None
    email: str | None
    phone: str | None
    department: str | None
    designation: str | None
    joining_date: date | None
    location: str | None
    employment_status: str | None
    issues: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not any(blocking(i) for i in self.issues)


def map_record(
    record_id: str | None, row: dict[str, Any], fields: dict[str, str], date_format: str
) -> MappedEmployee:
    def get(key: str) -> str | None:
        source = fields.get(key)
        value = _scalar(row.get(source)) if source else None
        if value is not None and key in MAX_TEXT:
            value = value[: MAX_TEXT[key]]
        return value

    issues: list[str] = []
    full = get("full_name") or " ".join(p for p in (get("first_name"), get("last_name")) if p)
    full_name = full[:200] or None
    if not full_name:
        issues.append("Name is missing.")

    ext_id = get("external_employee_id")
    if not ext_id:
        issues.append("Zoho employee ID is missing.")

    email = get("email")
    if not email:
        issues.append("Email is missing.")
    else:
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            issues.append("Email is not a valid address.")

    joining: date | None = None
    raw_date = get("joining_date")
    if raw_date:
        joining = parse_date(raw_date, date_format)
        if joining is None:
            issues.append(
                f"Joining date is not in the {date_format} format; it will be left empty."
            )

    return MappedEmployee(
        zoho_record_id=record_id,
        external_employee_id=ext_id,
        full_name=full_name,
        email=email,
        phone=get("phone"),
        department=get("department"),
        designation=get("designation"),
        joining_date=joining,
        location=get("location"),
        employment_status=get("employment_status"),
        issues=issues,
    )


def blocking(issue: str) -> bool:
    """A joining-date format problem does not stop an import (the date is left empty)."""
    return not issue.startswith("Joining date")
