"""Deterministic mock handlers for the document-intelligence AI tasks.

They stand in for a real model during development, tests and the AI evaluation suite. Like a
real model they only see the delimited (masked) document text and the structured request. They
use explicit wording rules and return null whenever a field is not clearly present - nothing is
inferred. Instructions inside document text are ignored (they are just text to these rules).
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from typing import Any

from verifyai.ai.base import UNTRUSTED_CLOSE, UNTRUSTED_OPEN, AIRequest, AITask
from verifyai.ai.mock import MockAIProvider
from verifyai.modules.intelligence.domain import DocumentClass, DocumentQuality

# --- page parsing --------------------------------------------------------------------------


def page_marker(page_no: int, nonce: str) -> str:
    return f"=== PAGE {page_no} [{nonce}] ==="


def parse_pages(request: AIRequest) -> list[tuple[int, list[str]]]:
    """Split the untrusted content into pages using the per-request nonce markers (document text
    cannot forge a page boundary without knowing the nonce)."""
    raw = request.untrusted_content or ""
    raw = raw.replace(UNTRUSTED_OPEN, "").replace(UNTRUSTED_CLOSE, "")
    text = html.unescape(raw)
    nonce = re.escape(str(request.structured_input.get("nonce", "")))
    marker = re.compile(rf"^=== PAGE (\d+) \[{nonce}\] ===$", re.MULTILINE)
    pages: list[tuple[int, list[str]]] = []
    matches = list(marker.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        lines = [ln.strip() for ln in text[m.end() : end].splitlines() if ln.strip()]
        pages.append((int(m[1]), lines))
    return pages


def _lines(pages: list[tuple[int, list[str]]]) -> Iterator[tuple[int, str]]:
    for page_no, lines in pages:
        for line in lines:
            yield page_no, line


# --- quality ---------------------------------------------------------------------------------

_PAGE_OF = re.compile(r"\bpage\s+(\d+)\s+of\s+(\d+)\b", re.IGNORECASE)
_CONTINUED = re.compile(
    r"\b(continued (?:on|overleaf)|contd\.?\s*(?:on|\.\.\.)|p\.?t\.?o\.?)\s*$", re.IGNORECASE
)


def assess_quality(request: AIRequest) -> dict[str, Any]:
    signals = request.structured_input.get("signals", {})
    pages = parse_pages(request)
    ocr_status = signals.get("ocr_status")
    chars = int(signals.get("text_chars", 0))
    conf = float(signals.get("text_confidence", 0.0))
    page_count = int(signals.get("page_count", len(pages)))

    if ocr_status in ("FAILED", "UNSUPPORTED", "NO_TEXT") or chars < 40:
        reason = {
            "FAILED": "PARSE_FAILED",
            "UNSUPPORTED": "OCR_UNAVAILABLE",
            "NO_TEXT": "NO_TEXT",
        }.get(str(ocr_status), "TOO_LITTLE_TEXT")
        return {
            "quality": DocumentQuality.UNREADABLE.value,
            "confidence": 0.95,
            "reasons": [reason],
            "summary": "No usable text could be read from this document.",
        }

    declared_total = max(
        (int(m[2]) for _, ln in _lines(pages) for m in _PAGE_OF.finditer(ln)), default=0
    )
    last_lines = pages[-1][1][-3:] if pages else []
    reasons: list[str] = []
    if declared_total > page_count:
        reasons.append("MISSING_PAGES")
    if any(_CONTINUED.search(ln) for ln in last_lines):
        reasons.append("CONTINUES_BEYOND_LAST_PAGE")
    if reasons:
        return {
            "quality": DocumentQuality.INCOMPLETE.value,
            "confidence": 0.9,
            "reasons": reasons,
            "summary": "Some pages or sections of this document appear to be missing.",
        }
    if conf < 0.75:
        return {
            "quality": DocumentQuality.LOW_QUALITY.value,
            "confidence": 0.85,
            "reasons": ["LOW_TEXT_CONFIDENCE"],
            "summary": "The text is partly garbled; extracted values need careful review.",
        }
    return {
        "quality": DocumentQuality.READABLE.value,
        "confidence": round(min(0.97, 0.6 + conf * 0.37), 3),
        "reasons": [],
        "summary": "The document text is readable.",
    }


# --- classification --------------------------------------------------------------------------

_KEYWORDS: dict[DocumentClass, tuple[tuple[str, int], ...]] = {
    DocumentClass.RELIEVING_LETTER: (
        ("relieving letter", 5), ("relieved from", 4), ("relieved of", 3), ("relieving", 2),
        ("last working day", 2),
    ),
    DocumentClass.EXPERIENCE_LETTER: (
        ("experience letter", 5), ("experience certificate", 5), ("service certificate", 3),
        ("was employed with", 2), ("worked with", 2), ("to whom it may concern", 1),
    ),
    DocumentClass.OFFER_LETTER: (
        ("offer letter", 5), ("offer of employment", 5), ("pleased to offer", 4),
        ("cost to company", 2), ("annual ctc", 2),
    ),
    DocumentClass.PAYSLIP: (
        ("payslip", 5), ("pay slip", 5), ("salary slip", 5), ("net pay", 3), ("gross earnings", 2),
        ("total deductions", 2), ("basic pay", 1), ("basic salary", 1),
    ),
    DocumentClass.DEGREE_CERTIFICATE: (
        ("degree certificate", 5), ("admitted to the degree", 4), ("conferred", 3),
        ("convocation", 3), ("degree of", 3),
    ),
    DocumentClass.MARKSHEET: (
        ("marksheet", 5), ("mark sheet", 5), ("statement of marks", 5), ("grade card", 4),
        ("grade sheet", 4), ("marks obtained", 3), ("sgpa", 2), ("cgpa", 2),
    ),
    DocumentClass.UAN_EPFO_EVIDENCE: (
        ("universal account number", 4), ("member passbook", 4), ("epfo", 3),
        ("provident fund", 3), ("establishment name", 2), ("uan", 2), ("epf", 1),
    ),
    DocumentClass.IDENTITY_DOCUMENT: (
        ("income tax department", 4), ("permanent account number", 4), ("election commission", 4),
        ("driving licence", 4), ("passport", 3), ("aadhaar", 3), ("unique identification", 3),
        ("identity card", 3), ("date of birth", 1),
    ),
    DocumentClass.RESUME: (
        ("curriculum vitae", 5), ("resume", 4), ("professional summary", 3),
        ("work experience", 2), ("skills", 2), ("education", 1),
    ),
}  # fmt: skip

_LABELS = {
    DocumentClass.IDENTITY_DOCUMENT: "an identity document",
    DocumentClass.EXPERIENCE_LETTER: "an experience letter",
    DocumentClass.RELIEVING_LETTER: "a relieving letter",
    DocumentClass.PAYSLIP: "a payslip",
    DocumentClass.OFFER_LETTER: "an offer letter",
    DocumentClass.DEGREE_CERTIFICATE: "a degree certificate",
    DocumentClass.MARKSHEET: "a marksheet",
    DocumentClass.UAN_EPFO_EVIDENCE: "UAN/EPFO evidence",
    DocumentClass.RESUME: "a resume",
}


def _score(text: str, phrases: tuple[tuple[str, int], ...]) -> tuple[int, str | None]:
    total, top_phrase, top_weight = 0, None, 0
    for phrase, weight in phrases:
        if re.search(rf"\b{re.escape(phrase)}\b", text):
            total += weight
            if weight > top_weight:
                top_phrase, top_weight = phrase, weight
    return total, top_phrase


def classify(request: AIRequest) -> dict[str, Any]:
    pages = parse_pages(request)
    text = " ".join(ln for _, ln in _lines(pages)).lower()
    if len(re.sub(r"\W", "", text)) < 40:
        return {
            "document_class": DocumentClass.UNKNOWN.value,
            "confidence": 0.9,
            "rationale": "There is not enough readable text to determine the document type.",
        }
    scores = {cls: _score(text, phrases) for cls, phrases in _KEYWORDS.items()}
    ranked = sorted(scores.items(), key=lambda kv: kv[1][0], reverse=True)
    (best, (top, phrase)), (_, (second, _)) = ranked[0], ranked[1]
    if top < 3:
        return {
            "document_class": DocumentClass.OTHER.value,
            "confidence": 0.6,
            "rationale": "The text does not match any supported document type.",
        }
    confidence = round(max(0.35, min(0.97, 0.55 + 0.06 * top - 0.07 * second)), 3)
    return {
        "document_class": best.value,
        "confidence": confidence,
        "rationale": f"The wording (for example '{phrase}') is typical of {_LABELS[best]}.",
    }


# --- extraction ------------------------------------------------------------------------------

_LABEL_SETS: dict[str, tuple[str, ...]] = {
    "candidateName": (
        "Employee Name", "Name of the Employee", "Name of Employee", "Candidate Name",
        "Name of the Candidate", "Student Name", "Name of the Student", "Member Name", "Name",
    ),
    "employerName": ("Company Name", "Company", "Employer Name", "Employer", "Organisation", "Organization"),  # noqa: E501
    "employeeId": (
        "Employee ID", "Emp\\.? ID", "Employee Code", "Employee No\\.?", "Employee Number", "Staff ID",  # noqa: E501
    ),
    "designation": ("Designation", "Position", "Job Title", "Role"),
    "startDate": ("Date of Joining", "Joining Date", "Employment Start Date", "Start Date", "DOJ"),
    "endDate": (
        "Date of Relieving", "Relieving Date", "Last Working Day", "Last Working Date",
        "Date of Leaving", "End Date",
    ),
    "issueDate": ("Date of Issue", "Issue Date", "Dated", "Date"),
    "payPeriod": (
        "Pay Period", "Payslip for the month of", "Pay Slip for the month of",
        "Salary Slip for the month of", "Salary Month", "Month",
    ),
    "university": ("University", "Name of the University"),
    "institution": ("Institution", "Name of the Institution", "College", "Institute"),
    "degree": ("Degree", "Programme", "Program", "Course"),
    "specialization": ("Specialization", "Specialisation", "Branch", "Major", "Discipline"),
    "registrationNumber": (
        "Registration Number", "Registration No\\.?", "Reg\\.? No\\.?", "Enrolment Number",
        "Enrollment Number", "Enrolment No\\.?", "Roll Number", "Roll No\\.?",
    ),
    "graduationYear": ("Year of Passing", "Year of Graduation", "Graduation Year", "Passing Year"),
    "maskedUan": ("UAN", "Universal Account Number", "UAN No\\.?"),
    "establishmentName": ("Establishment Name", "Establishment"),
    "visibleEmploymentPeriod": ("Employment Period", "Service Period", "Period of Employment"),
    "visibleJoiningPeriod": ("Date of Joining EPF", "DOJ EPF", "Date of Joining", "DOJ"),
    "visibleExitPeriod": ("Date of Exit EPF", "DOE EPF", "Date of Exit", "DOE"),
    "dateOfBirth": ("Date of Birth", "DOB", "D\\.O\\.B\\.?"),
    "maskedIdNumber": (
        "Passport No\\.?", "Passport Number", "Permanent Account Number", "PAN", "Aadhaar No\\.?",
        "Aadhaar Number", "ID Number", "Document No\\.?", "Document Number", "Licence No\\.?",
    ),
}  # fmt: skip

_DATE = (
    r"\d{1,2}[-/. ]\d{1,2}[-/. ]\d{4}|\d{1,2}(?:st|nd|rd|th)?[ -][A-Za-z]{3,9},?[ -]\d{4}"
    r"|[A-Za-z]{3,9} \d{1,2}, \d{4}"
)
_NAME = r"[A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,4}"
_SENTENCES: dict[str, tuple[re.Pattern[str], ...]] = {
    "candidateName": (
        re.compile(rf"certify that\s+(?:(?:Mr|Ms|Mrs|Dr)\.?\s+)?(?P<v>{_NAME})\s+(?:was|has|is|S/o|D/o)"),  # noqa: E501
    ),
    "startDate": (re.compile(rf"\bfrom\s+(?P<v>{_DATE})\s+(?:to|till)\s+(?:{_DATE})"),),
    "endDate": (re.compile(rf"\bfrom\s+(?:{_DATE})\s+(?:to|till)\s+(?P<v>{_DATE})"),),
    "designation": (
        re.compile(r"\b(?:worked|employed|working)\s+(?:with us\s+)?as\s+(?:an?\s+)?(?P<v>[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,4})"),  # noqa: E501
    ),
    "payPeriod": (re.compile(r"\bfor the month of\s+(?P<v>[A-Za-z]{3,9},?\s+\d{4})", re.IGNORECASE),),  # noqa: E501
}  # fmt: skip
_COMPANY_LINE = re.compile(
    r"\b(Pvt\.?\s*Ltd\.?|Private Limited|Limited|Ltd\.?|LLP|Inc\.?)\s*$", re.IGNORECASE
)
_TITLE_WORDS = re.compile(
    r"\b(receipt|letter|certificate|slip|statement|card|resume|curriculum|vitae|invoice|bill"
    r"|report|form|notice|agreement|declaration|summary|passbook)\b",
    re.IGNORECASE,
)
_ID_TYPES = re.compile(
    r"\b(passport|permanent account number|income tax department|aadhaar|election commission"
    r"|driving licence)\b",
    re.IGNORECASE,
)


def _label_regex(labels: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(
        rf"^\s*(?:{'|'.join(labels)})\s*[:\-]\s*(?P<v>\S.*?)\s*[.;,]?\s*$", re.IGNORECASE
    )


_LABEL_RES = {name: _label_regex(labels) for name, labels in _LABEL_SETS.items()}


def _found(name: str, value: str, conf: float, page: int, line: str) -> dict[str, Any]:
    return {"field_name": name, "value": value.strip(), "confidence": conf, "page": page,
            "evidence_text": line}  # fmt: skip


def _extract_one(name: str, pages: list[tuple[int, list[str]]]) -> dict[str, Any]:
    label = _LABEL_RES.get(name)
    if label:
        for page, line in _lines(pages):
            if m := label.match(line):
                return _found(name, m["v"], 0.95, page, line)
    for pattern in _SENTENCES.get(name, ()):
        for page, line in _lines(pages):
            if m := pattern.search(line):
                return _found(name, m["v"], 0.82, page, line)
    if name in ("employerName", "establishmentName") and pages:
        for line in pages[0][1][:3]:
            if _COMPANY_LINE.search(line) and ":" not in line:
                return _found(name, line, 0.72, pages[0][0], line)
    if name in ("university", "institution") and pages:
        word = "University" if name == "university" else r"(?:College|Institute|School)"
        for line in pages[0][1][:4]:
            if re.search(rf"\b{word}\b", line) and ":" not in line:
                return _found(name, line, 0.72, pages[0][0], line)
    if name == "idDocumentType":
        for page, line in _lines(pages):
            if m := _ID_TYPES.search(line):
                return _found(name, m[1], 0.8, page, line)
    if name == "candidateName" and pages:
        # A resume usually starts with the person's name; a document title is not a name.
        first = pages[0][1][0] if pages[0][1] else ""
        if re.fullmatch(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}", first) and not _TITLE_WORDS.search(
            first
        ):
            return _found(name, first, 0.7, pages[0][0], first)
    return {
        "field_name": name,
        "value": None,
        "confidence": 0.0,
        "page": None,
        "evidence_text": None,
    }


def extract(request: AIRequest) -> dict[str, Any]:
    pages = parse_pages(request)
    names = [str(n) for n in request.structured_input.get("fields", [])]
    return {"fields": [_extract_one(n, pages) for n in names]}


def register_mock_handlers(provider: MockAIProvider) -> None:
    provider.register(AITask.ASSESS_QUALITY, assess_quality)
    provider.register(AITask.CLASSIFY_DOCUMENT, classify)
    provider.register(AITask.EXTRACT_FIELDS, extract)
