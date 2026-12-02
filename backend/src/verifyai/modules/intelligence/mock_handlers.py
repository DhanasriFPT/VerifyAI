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
from verifyai.modules.intelligence.normalize import normalize_date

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


def _null(name: str) -> dict[str, Any]:
    return {"field_name": name, "value": None, "confidence": 0.0, "page": None,
            "evidence_text": None}  # fmt: skip


def _from_label(name: str, pages: list[tuple[int, list[str]]]) -> dict[str, Any] | None:
    label = _LABEL_RES.get(name)
    if label:
        for page, line in _lines(pages):
            if m := label.match(line):
                return _found(name, m["v"], 0.95, page, line)
    return None


def _extract_one(name: str, pages: list[tuple[int, list[str]]]) -> dict[str, Any]:
    if hit := _from_label(name, pages):
        return hit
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


# --- resumes ---------------------------------------------------------------------------------
# A resume is free-form. These rules read only the *first* entry of the experience and education
# sections (resumes list the most recent first) and only when it is clearly structured. Anything
# ambiguous stays null: an employer needs a company suffix, a date needs at least a month and a
# year, a degree needs a recognised degree name. Confidence is lower than for labelled letters.

RESUME_CONFIDENCE = 0.65
RESUME_FIELDS = frozenset({
    "employerName", "designation", "startDate", "endDate",
    "degree", "university", "institution", "graduationYear",
})  # fmt: skip
_SECTION = re.compile(
    r"^(?P<h>work experience|professional experience|experience|employment history|employment"
    r"|career history|education|educational qualifications?|academic qualifications?"
    r"|qualifications?|academics|skills|technical skills|projects|certifications?|summary"
    r"|professional summary|profile|achievements|awards|languages|interests|hobbies"
    r"|personal details|declaration|references)\s*:?$",
    re.IGNORECASE,
)
_EXPERIENCE_HEADINGS = ("work experience", "professional experience", "experience",
                        "employment history", "employment", "career history")  # fmt: skip
_EDUCATION_HEADINGS = ("education", "educational qualification", "educational qualifications",
                       "academic qualification", "academic qualifications", "qualification",
                       "qualifications", "academics")  # fmt: skip
_MONTH_DATE = (
    r"(?:\d{1,2}[-/. ])?(?:[A-Za-z]{3,9}\.?,?\s+\d{4}|\d{1,2}[-/]\d{4})"
    r"|\d{1,2}[-/. ]\d{1,2}[-/. ]\d{4}"
)
_RANGE = re.compile(
    rf"(?P<s>{_MONTH_DATE})\s*(?:-|–|to|till|until)\s*(?P<e>{_MONTH_DATE}|present|current|till date|date)",  # noqa: E501, RUF001
    re.IGNORECASE,
)
_COMPANY = re.compile(  # the company word must end the name ("... Pvt Ltd", "... Technologies")
    r"\b(Pvt\.?\s*Ltd|Private Limited|Limited|Ltd|LLP|Inc|Corporation|Corp"
    r"|Technologies|Solutions|Systems|Services|Consulting|Labs)\.?\s*$",
    re.IGNORECASE,
)
_DEGREE = re.compile(
    r"\b(?P<d>B\.?\s?Tech|M\.?\s?Tech|B\.?\s?E|M\.?\s?E|B\.?\s?Sc|M\.?\s?Sc|B\.?\s?Com|M\.?\s?Com"
    r"|BCA|MCA|MBA|BBA|Ph\.?\s?D|B\.?\s?Arch|LL\.?\s?B|Bachelor of [A-Z][A-Za-z ]+?"
    r"|Master of [A-Z][A-Za-z ]+?|Diploma in [A-Z][A-Za-z ]+?)\.?(?=\s*(?:,|\(|-|–|\bin\b|$))",  # noqa: RUF001
)
_YEAR = re.compile(r"\b(19[5-9]\d|20\d{2})\b")
_TITLE = re.compile(r"^[A-Z][A-Za-z/&.-]*(?:\s+[A-Za-z/&.-]+){0,5}$")
_ROLE = re.compile(
    r"\b(Engineer|Developer|Programmer|Manager|Analyst|Consultant|Lead|Architect|Designer"
    r"|Intern|Trainee|Associate|Specialist|Officer|Executive|Administrator|Tester|Scientist"
    r"|Director|Head|Coordinator|Accountant|Supervisor|Technician|Representative)\b"
)


def _section(
    pages: list[tuple[int, list[str]]], headings: tuple[str, ...]
) -> list[tuple[int, str]]:
    """Lines of the first section whose heading is one of ``headings`` (across pages)."""
    out: list[tuple[int, str]] = []
    inside = False
    for page, line in _lines(pages):
        m = _SECTION.match(line)
        if m:
            if inside:
                break
            inside = m["h"].lower() in headings
            continue
        if inside:
            out.append((page, line))
    return out


def _parts(line: str) -> list[str]:
    return [p.strip() for p in re.split(r"\s*[,|]\s*|\s+at\s+|\s+-\s+(?=[A-Z])", line) if p.strip()]


def _is_title(text: str) -> bool:
    return bool(_TITLE.match(text) and _ROLE.search(text) and not _YEAR.search(text))


def _is_company(text: str) -> bool:
    return bool(_COMPANY.search(text)) and not _ROLE.search(text)


def _before_dates(line: str) -> str:
    m = _RANGE.search(line)
    return line[: m.start()] if m else line


def _names_company(line: str) -> bool:
    return any(_is_company(p) for p in _parts(_before_dates(line)))


def _resume_employment(pages: list[tuple[int, list[str]]]) -> dict[str, tuple[str, int, str]]:
    """Most recent entry: the first line naming a company, with the title on that line or the
    line just before/after it, and a month-level date range on that line or the next two."""
    lines = _section(pages, _EXPERIENCE_HEADINGS)[:6]
    at = next((i for i, (_, ln) in enumerate(lines) if _names_company(ln)), None)
    if at is None:
        return {}
    found: dict[str, tuple[str, int, str]] = {}
    page, line = lines[at]
    rng = _RANGE.search(line)
    for part in _parts(line[: rng.start()] if rng else line):
        if "employerName" not in found and _is_company(part):
            found["employerName"] = (part.rstrip(".,"), page, line)
        elif "designation" not in found and _is_title(part):
            found["designation"] = (part, page, line)
    if "designation" not in found:
        for k in (at - 1, at + 1):
            if 0 <= k < len(lines) and _is_title(lines[k][1]):
                found["designation"] = (lines[k][1], lines[k][0], lines[k][1])
                break
    for k in (at, at + 1, at + 2):
        if k < len(lines) and (r := _RANGE.search(lines[k][1])):
            start, end = r["s"].strip(), r["e"].strip()
            if normalize_date(start):
                found["startDate"] = (start, lines[k][0], lines[k][1])
            if normalize_date(end):
                found["endDate"] = (end, lines[k][0], lines[k][1])
            break
    return found


def _resume_education(pages: list[tuple[int, list[str]]]) -> dict[str, tuple[str, int, str]]:
    for page, line in _section(pages, _EDUCATION_HEADINGS):
        m = _DEGREE.search(line)
        if not m:
            continue
        found = {"degree": (m["d"].strip(), page, line)}
        for part in _parts(line):
            if "university" not in found and re.search(r"\bUniversity\b", part):
                found["university"] = (part, page, line)
            elif "institution" not in found and re.search(r"\b(College|Institute|School)\b", part):
                found["institution"] = (part, page, line)
        years = _YEAR.findall(line)
        if years:
            found["graduationYear"] = (years[-1], page, line)
        return found
    return {}


def _from_resume(name: str, pages: list[tuple[int, list[str]]]) -> dict[str, Any] | None:
    hits = {**_resume_employment(pages), **_resume_education(pages)}
    if name in hits:
        value, page, line = hits[name]
        return _found(name, value, RESUME_CONFIDENCE, page, line)
    return None


def extract(request: AIRequest) -> dict[str, Any]:
    pages = parse_pages(request)
    names = [str(n) for n in request.structured_input.get("fields", [])]
    is_resume = request.structured_input.get("document_class") == DocumentClass.RESUME.value
    out = []
    for n in names:
        if is_resume and n in RESUME_FIELDS:
            # Resumes: the section rules, then an explicit label - never the letter rules
            # (a sentence in a resume summary is not the employment record).
            out.append(_from_resume(n, pages) or _from_label(n, pages) or _null(n))
        else:
            out.append(_extract_one(n, pages))
    return {"fields": out}


def register_mock_handlers(provider: MockAIProvider) -> None:
    provider.register(AITask.ASSESS_QUALITY, assess_quality)
    provider.register(AITask.CLASSIFY_DOCUMENT, classify)
    provider.register(AITask.EXTRACT_FIELDS, extract)
