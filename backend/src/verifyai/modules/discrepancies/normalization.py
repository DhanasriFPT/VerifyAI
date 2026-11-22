"""Comparison normalisation for the preliminary discrepancy engine (deterministic, no AI).

Two values are compared in up to two steps:

1. **Basic normalisation** - Unicode NFKC, upper case, ``&`` as ``AND``, punctuation replaced by
   spaces, whitespace collapsed. Values equal at this step are an ``EXACT`` match.
2. **Approved mappings** - a small, reviewed list of equivalences (company legal suffixes,
   degree abbreviations, designation abbreviations, specialisation abbreviations, honorifics,
   identifier separators, month-precision dates). Values equal only after this step are a
   ``NORMALIZED`` match: a *possible* match that is shown as such to the analyst.

Everything else is a ``MISMATCH`` and needs human review. There is deliberately no fuzzy or
similarity matching: "Senior QA Engineer" and "QA Engineer" are different values.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from verifyai.modules.intelligence.normalize import normalize_date


class MatchLevel(StrEnum):
    EXACT = "EXACT"
    NORMALIZED = "NORMALIZED"  # equal only after an approved mapping -> possible match
    MISMATCH = "MISMATCH"


class Mapping(StrEnum):
    """Names of the approved mappings, recorded with every NORMALIZED match."""

    COMPANY_SUFFIX = "COMPANY_SUFFIX"
    ORGANIZATION_ABBREVIATION = "ORGANIZATION_ABBREVIATION"
    DEGREE_ABBREVIATION = "DEGREE_ABBREVIATION"
    DEGREE_QUALIFIER = "DEGREE_QUALIFIER"
    SPECIALIZATION_ABBREVIATION = "SPECIALIZATION_ABBREVIATION"
    DESIGNATION_ABBREVIATION = "DESIGNATION_ABBREVIATION"
    HONORIFIC = "HONORIFIC"
    DECLARED_OTHER_NAME = "DECLARED_OTHER_NAME"
    IDENTIFIER_SEPARATORS = "IDENTIFIER_SEPARATORS"
    DATE_MONTH_PRECISION = "DATE_MONTH_PRECISION"
    DATE_FORMAT = "DATE_FORMAT"


@dataclass(frozen=True)
class Comparison:
    level: MatchLevel
    left: str | None  # canonical form used for the comparison
    right: str | None
    mappings: tuple[Mapping, ...] = ()

    @property
    def matched(self) -> bool:
        return self.level != MatchLevel.MISMATCH


# --- basic -----------------------------------------------------------------------------------

_PUNCT = re.compile(r"[^\w\s]|_")


def basic(value: str | None) -> str:
    """Case, whitespace and punctuation normalisation."""
    if not value:
        return ""
    v = unicodedata.normalize("NFKC", value).upper().replace("&", " AND ")
    v = _PUNCT.sub(" ", v)
    return " ".join(v.split())


def _compare(a: str | None, b: str | None, canonical: type[_Canon] | None = None) -> Comparison:
    ba, bb = basic(a), basic(b)
    if ba == bb:
        return Comparison(MatchLevel.EXACT, ba, bb)
    if canonical is not None:
        ca, cb = canonical.of(a), canonical.of(b)
        if ca.equals(cb):
            return Comparison(
                MatchLevel.NORMALIZED, ca.text, cb.text, tuple(sorted(ca.mappings | cb.mappings))
            )
        return Comparison(MatchLevel.MISMATCH, ca.text, cb.text)
    return Comparison(MatchLevel.MISMATCH, ba, bb)


class _Canon:
    """A canonical form plus the approved mappings that produced it."""

    def __init__(self, text: str, mappings: set[Mapping] | None = None) -> None:
        self.text = text
        self.mappings: set[Mapping] = mappings or set()

    @classmethod
    def of(cls, value: str | None) -> _Canon:
        return cls(basic(value))

    def equals(self, other: _Canon) -> bool:
        return self.text == other.text


def compare_text(a: str | None, b: str | None) -> Comparison:
    return _compare(a, b)


# --- organisations ---------------------------------------------------------------------------

# Legal-form suffixes (multi-word forms first). Canonical code -> accepted spellings.
_SUFFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("PVT LTD", ("PRIVATE LIMITED", "PVT LIMITED", "PRIVATE LTD", "PVT LTD", "P LTD")),
    ("LTD", ("LIMITED", "LTD")),
    ("LLP", ("LIMITED LIABILITY PARTNERSHIP", "LLP")),
    ("INC", ("INCORPORATED", "INC")),
    ("CORP", ("CORPORATION", "CORP")),
    ("CO", ("COMPANY", "CO")),
    ("LLC", ("LLC",)),
)
_ORG_PREFIXES = re.compile(r"^(?:M S |MESSRS |THE )+")
# Approved whole-word abbreviations inside organisation names.
_ORG_WORDS = {
    "INTL": "INTERNATIONAL",
    "SVCS": "SERVICES",
    "SOLNS": "SOLUTIONS",
    "MFG": "MANUFACTURING",
}


class OrgCanon(_Canon):
    def __init__(self, core: str, suffix: str | None, mappings: set[Mapping]) -> None:
        super().__init__(f"{core} {suffix}".strip() if suffix else core, mappings)
        self.core, self.suffix = core, suffix

    @classmethod
    def of(cls, value: str | None) -> OrgCanon:
        b = basic(value)
        mappings: set[Mapping] = set()
        stripped = _ORG_PREFIXES.sub("", b)
        if stripped != b:
            mappings.add(Mapping.ORGANIZATION_ABBREVIATION)
        suffix: str | None = None
        for code, spellings in _SUFFIXES:
            for s in spellings:
                if stripped == s or stripped.endswith(f" {s}"):
                    suffix = code
                    stripped = stripped[: -len(s)].strip()
                    if s != code:
                        mappings.add(Mapping.COMPANY_SUFFIX)
                    break
            if suffix:
                break
        words = []
        for w in stripped.split():
            mapped = _ORG_WORDS.get(w, w)
            if mapped != w:
                mappings.add(Mapping.ORGANIZATION_ABBREVIATION)
            words.append(mapped)
        return cls(" ".join(words), suffix, mappings)

    def equals(self, other: _Canon) -> bool:
        if not isinstance(other, OrgCanon) or self.core != other.core or not self.core:
            return False
        if self.suffix and other.suffix:
            # "Pvt Ltd" and "Ltd" are different legal forms: keep them reviewable.
            return self.suffix == other.suffix
        if self.suffix != other.suffix:
            # One side omits the legal suffix entirely: a possible match only.
            self.mappings.add(Mapping.COMPANY_SUFFIX)
        return True


def canonical_org(value: str | None) -> str:
    return OrgCanon.of(value).text


def compare_org(a: str | None, b: str | None) -> Comparison:
    return _compare(a, b, OrgCanon)


# --- degrees and specialisations ---------------------------------------------------------------

_DEGREES: dict[str, str] = {
    "BTECH": "BACHELOR OF TECHNOLOGY",
    "BE": "BACHELOR OF ENGINEERING",
    "BENG": "BACHELOR OF ENGINEERING",
    "MTECH": "MASTER OF TECHNOLOGY",
    "ME": "MASTER OF ENGINEERING",
    "MENG": "MASTER OF ENGINEERING",
    "BSC": "BACHELOR OF SCIENCE",
    "MSC": "MASTER OF SCIENCE",
    "BCOM": "BACHELOR OF COMMERCE",
    "MCOM": "MASTER OF COMMERCE",
    "BA": "BACHELOR OF ARTS",
    "MA": "MASTER OF ARTS",
    "BCA": "BACHELOR OF COMPUTER APPLICATIONS",
    "MCA": "MASTER OF COMPUTER APPLICATIONS",
    "BBA": "BACHELOR OF BUSINESS ADMINISTRATION",
    "MBA": "MASTER OF BUSINESS ADMINISTRATION",
    "PHD": "DOCTOR OF PHILOSOPHY",
}
# "Bachelor of Technology in Computer Science", "B.Tech (CSE)", "B.E. - Mechanical"
_DEGREE_QUALIFIER = re.compile(r"\s*(?:\(|\bIN\b|\s-\s|,).*$", re.IGNORECASE)


class DegreeCanon(_Canon):
    @classmethod
    def of(cls, value: str | None) -> DegreeCanon:
        mappings: set[Mapping] = set()
        raw = value or ""
        head = _DEGREE_QUALIFIER.sub("", raw)
        if head.strip() and head != raw:
            mappings.add(Mapping.DEGREE_QUALIFIER)
            raw = head
        b = basic(raw)
        compact = b.replace(" ", "")
        if compact in _DEGREES:
            full = _DEGREES[compact]
            if full != b:
                mappings.add(Mapping.DEGREE_ABBREVIATION)
            b = full
        return cls(b, mappings)


def compare_degree(a: str | None, b: str | None) -> Comparison:
    return _compare(a, b, DegreeCanon)


_SPECIALIZATIONS: dict[str, str] = {
    "CSE": "COMPUTER SCIENCE AND ENGINEERING",
    "CS": "COMPUTER SCIENCE",
    "IT": "INFORMATION TECHNOLOGY",
    "ECE": "ELECTRONICS AND COMMUNICATION ENGINEERING",
    "EEE": "ELECTRICAL AND ELECTRONICS ENGINEERING",
    "EE": "ELECTRICAL ENGINEERING",
    "MECH": "MECHANICAL ENGINEERING",
    "CIVIL": "CIVIL ENGINEERING",
}


class SpecializationCanon(_Canon):
    @classmethod
    def of(cls, value: str | None) -> SpecializationCanon:
        b = basic(value)
        if b in _SPECIALIZATIONS:
            return cls(_SPECIALIZATIONS[b], {Mapping.SPECIALIZATION_ABBREVIATION})
        return cls(b)


def compare_specialization(a: str | None, b: str | None) -> Comparison:
    return _compare(a, b, SpecializationCanon)


# --- designations ----------------------------------------------------------------------------

_DESIGNATION_WORDS = {
    "SR": "SENIOR",
    "JR": "JUNIOR",
    "ASST": "ASSISTANT",
    "ASSOC": "ASSOCIATE",
    "MGR": "MANAGER",
    "ENGR": "ENGINEER",
    "EXEC": "EXECUTIVE",
    "SW": "SOFTWARE",
}


class DesignationCanon(_Canon):
    @classmethod
    def of(cls, value: str | None) -> DesignationCanon:
        words, mappings = [], set()
        for w in basic(value).split():
            mapped = _DESIGNATION_WORDS.get(w, w)
            if mapped != w:
                mappings.add(Mapping.DESIGNATION_ABBREVIATION)
            words.append(mapped)
        return cls(" ".join(words), mappings)


def compare_designation(a: str | None, b: str | None) -> Comparison:
    """Abbreviations only. A different seniority or role word is always a mismatch."""
    return _compare(a, b, DesignationCanon)


# --- names and identifiers ----------------------------------------------------------------------

_HONORIFICS = {"MR", "MRS", "MS", "MISS", "DR", "SHRI", "SMT", "KUM", "SRI"}


class NameCanon(_Canon):
    @classmethod
    def of(cls, value: str | None) -> NameCanon:
        words = basic(value).split()
        mappings: set[Mapping] = set()
        while words and words[0] in _HONORIFICS:
            words.pop(0)
            mappings.add(Mapping.HONORIFIC)
        return cls(" ".join(words), mappings)


def compare_name(a: str | None, b: str | None) -> Comparison:
    """No initials expansion, re-ordering or similarity: those stay reviewable."""
    return _compare(a, b, NameCanon)


class IdentifierCanon(_Canon):
    @classmethod
    def of(cls, value: str | None) -> IdentifierCanon:
        b = basic(value)
        compact = b.replace(" ", "")
        return cls(compact, {Mapping.IDENTIFIER_SEPARATORS} if compact != b else set())


def compare_identifier(a: str | None, b: str | None) -> Comparison:
    return _compare(a, b, IdentifierCanon)


def compare_masked(a: str | None, b: str | None) -> Comparison:
    """Masked identifiers are compared on their last four characters only."""
    la, lb = basic(a).replace(" ", "")[-4:], basic(b).replace(" ", "")[-4:]
    level = MatchLevel.EXACT if la and la == lb else MatchLevel.MISMATCH
    return Comparison(level, la or None, lb or None)


# --- dates ------------------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class PartialDate:
    """A calendar date that may be known only to month precision."""

    year: int
    month: int
    day: int | None = None

    @classmethod
    def parse(cls, value: str | date | None) -> PartialDate | None:
        """Accepts ``date`` objects, ISO ``YYYY-MM-DD`` / ``YYYY-MM`` and the document formats
        handled by the extraction normaliser (e.g. ``01-07-2019``, ``Jul 2019``)."""
        if value is None:
            return None
        if isinstance(value, date):
            return cls(value.year, value.month, value.day)
        v = value.strip()
        m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", v)
        iso = v if m else normalize_date(v)
        if iso is None:
            return None
        m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", iso)
        if m is None:
            return None
        return cls(int(m[1]), int(m[2]), int(m[3]) if m[3] else None)

    @property
    def iso(self) -> str:
        return (
            f"{self.year:04d}-{self.month:02d}-{self.day:02d}"
            if self.day
            else f"{self.year:04d}-{self.month:02d}"
        )

    @property
    def month_key(self) -> tuple[int, int]:
        return (self.year, self.month)

    def first_day(self) -> date:
        return date(self.year, self.month, self.day or 1)


def compare_dates(a: str | date | None, b: str | date | None) -> Comparison:
    """Compared at the precision both sides have: a month-only date matches any day in that
    month (a possible match, recorded as ``DATE_MONTH_PRECISION``)."""
    pa, pb = PartialDate.parse(a), PartialDate.parse(b)
    if pa is None or pb is None:
        return Comparison(MatchLevel.MISMATCH, pa.iso if pa else None, pb.iso if pb else None)
    if pa.day and pb.day:
        if pa == pb:
            same_text = basic(str(a)) == basic(str(b))
            return Comparison(
                MatchLevel.EXACT if same_text else MatchLevel.NORMALIZED,
                pa.iso, pb.iso, () if same_text else (Mapping.DATE_FORMAT,),
            )  # fmt: skip
        return Comparison(MatchLevel.MISMATCH, pa.iso, pb.iso)
    if pa.month_key == pb.month_key:
        return Comparison(MatchLevel.NORMALIZED, pa.iso, pb.iso, (Mapping.DATE_MONTH_PRECISION,))
    return Comparison(MatchLevel.MISMATCH, pa.iso, pb.iso)


def parse_period(value: str | None) -> tuple[PartialDate | None, PartialDate | None, bool]:
    """``start/end`` (from the extraction normaliser) -> (start, end, end_is_present)."""
    if not value:
        return None, None, False
    if "/" not in value:
        p = PartialDate.parse(value)
        return p, p, False
    start, end = value.split("/", 1)
    if end.strip().lower() == "present":
        return PartialDate.parse(start), None, True
    return PartialDate.parse(start), PartialDate.parse(end), False


def compare_year(a: int | str | None, b: int | str | None) -> Comparison:
    ya = re.search(r"\b(19|20)\d{2}\b", str(a or ""))
    yb = re.search(r"\b(19|20)\d{2}\b", str(b or ""))
    va, vb = (ya[0] if ya else None), (yb[0] if yb else None)
    level = MatchLevel.EXACT if va and va == vb else MatchLevel.MISMATCH
    return Comparison(level, va, vb)
