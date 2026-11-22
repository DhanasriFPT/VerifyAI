"""Deterministic normalisation of extracted values (no AI involved).

Normalised values make later comparisons predictable: ISO dates (or ``YYYY-MM`` when only a month
is shown), upper-case names without honorifics, canonical company suffixes, compact identifiers.
A value that cannot be normalised keeps ``normalized_value = None``; it is never guessed.
"""

from __future__ import annotations

import re
from datetime import date

from verifyai.core.masking import mask_identifier
from verifyai.modules.intelligence.domain import FieldKind

_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
            ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
            ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}  # fmt: skip

_DMY = re.compile(r"^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})$")
_YMD = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_D_MON_Y = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?[-/ ,]+([A-Za-z]{3,9})[-/ ,.]+(\d{4})$")
_MON_D_Y = re.compile(r"^([A-Za-z]{3,9})[ .]+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})$")
_MON_Y = re.compile(r"^([A-Za-z]{3,9})[-/ ,.]+(\d{4})$")
_MM_Y = re.compile(r"^(\d{1,2})[-/](\d{4})$")
_HONORIFICS = re.compile(r"^(?:(?:mr|mrs|ms|miss|dr|shri|smt|kum)\.?\s+)+", re.IGNORECASE)
_SUFFIXES = (
    (re.compile(r"\bprivate\b"), "PVT"),
    (re.compile(r"\blimited\b"), "LTD"),
    (re.compile(r"\bcompany\b"), "CO"),
    (re.compile(r"\bcorporation\b"), "CORP"),
)


def _valid(y: int, m: int, d: int | None = None) -> bool:
    try:
        date(y, m, d or 1)
    except ValueError:
        return False
    return 1950 <= y <= 2100


def normalize_date(value: str) -> str | None:
    """ISO ``YYYY-MM-DD``; ``YYYY-MM`` when only month and year are present. Day-first for
    numeric dates (Indian convention)."""
    v = " ".join(value.strip().strip(".,").split())
    if m := _DMY.match(v):
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
        return f"{y:04d}-{mo:02d}-{d:02d}" if _valid(y, mo, d) else None
    if m := _YMD.match(v):
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        return f"{y:04d}-{mo:02d}-{d:02d}" if _valid(y, mo, d) else None
    if m := _D_MON_Y.match(v):
        mo2 = _MONTHS.get(m[2].lower())
        d, y = int(m[1]), int(m[3])
        return f"{y:04d}-{mo2:02d}-{d:02d}" if mo2 and _valid(y, mo2, d) else None
    if m := _MON_D_Y.match(v):
        mo2 = _MONTHS.get(m[1].lower())
        d, y = int(m[2]), int(m[3])
        return f"{y:04d}-{mo2:02d}-{d:02d}" if mo2 and _valid(y, mo2, d) else None
    if m := _MON_Y.match(v):
        mo2 = _MONTHS.get(m[1].lower())
        y = int(m[2])
        return f"{y:04d}-{mo2:02d}" if mo2 and _valid(y, mo2) else None
    if m := _MM_Y.match(v):
        mo, y = int(m[1]), int(m[2])
        return f"{y:04d}-{mo:02d}" if _valid(y, mo) else None
    return None


# Separators: "to"/"till"/"until", a hyphen or an en dash (U+2013) with spaces around it.
_PERIOD_SPLIT = re.compile(r"\s+(?:to|till|until)\s+|\s*[-–]\s+|\s+[-–]\s*")  # noqa: RUF001


def normalize_period(value: str) -> str | None:
    """``start/end`` from "07/2019 - 06/2023", "Jul 2019 to Jun 2023"; or a single month."""
    parts = _PERIOD_SPLIT.split(value.strip(), maxsplit=1)
    if len(parts) == 2:
        start = normalize_date(parts[0])
        end = (
            "present"
            if parts[1].strip().lower() in ("present", "date", "till date")
            else normalize_date(parts[1])
        )
        return f"{start}/{end}" if start and end else None
    return normalize_date(value)


def normalize_name(value: str) -> str | None:
    v = _HONORIFICS.sub("", " ".join(value.split()))
    v = re.sub(r"[^A-Za-z .'-]", "", v).replace(".", " ")
    v = " ".join(v.split()).upper()
    return v or None


def normalize_organization(value: str) -> str | None:
    v = " ".join(value.lower().replace("&", " and ").split())
    v = re.sub(r"[.,()]", " ", v)
    for pattern, repl in _SUFFIXES:
        v = pattern.sub(repl.lower(), v)
    v = " ".join(v.split()).upper()
    return v or None


def normalize_identifier(value: str) -> str | None:
    v = re.sub(r"\s+", "", value).upper()
    return v or None


def normalize_year(value: str) -> str | None:
    m = re.search(r"\b(19[5-9]\d|20\d{2})\b", value)
    return m[1] if m else None


def normalize_masked(value: str) -> str | None:
    """Last four characters only; never the full identifier."""
    compact = re.sub(r"[\s-]", "", value)
    return mask_identifier(compact) if len(compact) >= 4 else None


def normalize(kind: FieldKind, value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    match kind:
        case FieldKind.DATE:
            return normalize_date(value)
        case FieldKind.PERIOD:
            return normalize_period(value)
        case FieldKind.NAME:
            return normalize_name(value)
        case FieldKind.ORGANIZATION:
            return normalize_organization(value)
        case FieldKind.IDENTIFIER:
            return normalize_identifier(value)
        case FieldKind.YEAR:
            return normalize_year(value)
        case FieldKind.MASKED_IDENTIFIER:
            return normalize_masked(value)
        case FieldKind.TEXT:
            return " ".join(value.split()) or None
