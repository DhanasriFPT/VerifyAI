"""Synthetic end-to-end demo scenarios (Candidates A and B of the requirements document, and
Candidate C whose evidence is scanned / photographed and must be read with OCR).

Each scenario is driven through the real API in-process - HR creates and invites, the candidate
consents, enters information and uploads documents, the documents are analysed by the configured
(mock) AI and OCR, the analyst reviews every extracted value and completes extraction review, and
the deterministic rules run. Nothing is written directly to the database, so the demo exercises
the same validation, storage, OCR, AI, review, audit and comparison code as real use.

* Candidate A - Ananya Rao: BluePeak Software, QA Engineer, Jun 2022 - Oct 2025, B.Tech Computer
  Science 2022. Experience letter, relieving letter, payslip, degree certificate and two
  marksheets all match the declaration                 -> NO_MISMATCH_DETECTED
* Candidate B - Rahul Mehta: declared ABC Technologies, Senior QA Engineer, Jan 2022 - Dec 2024;
  experience letter and UAN evidence: QA Engineer, Mar 2022 - Nov 2024  -> REVIEW_REQUIRED
* Candidate C - Divya Krishnan: Northwind Analytics, Data Analyst, Aug 2021 - Mar 2025. Every
  document is an image or an image-only PDF (phone photo, office scans) - read with OCR; all
  match the declaration                                -> NO_MISMATCH_DETECTED

All names, organisations, numbers and documents are fictional. Every document states
"DEMO / SYNTHETIC DOCUMENT". Idempotent: a scenario whose candidate already exists is skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, NamedTuple

from verifyai.demo.synthetic_image import render, to_jpeg, to_png, to_scanned_pdf
from verifyai.demo.synthetic_pdf import synthetic_pdf

DEMO_TENANT = "demo-a.example.com"
EMPLOYMENT_DOCUMENTS = frozenset(
    {"EXPERIENCE_LETTER", "RELIEVING_LETTER", "PAYSLIP", "OFFER_LETTER", "UAN_EPFO_EVIDENCE"}
)
EDUCATION_DOCUMENTS = frozenset({"DEGREE_CERTIFICATE", "MARKSHEET"})


class DemoFile(NamedTuple):
    document_type: str
    filename: str
    data: bytes
    content_type: str


@dataclass(frozen=True)
class Scenario:
    key: str
    candidate_name: str
    email: str
    employer: str  # as declared by the candidate
    designation: str
    start: str  # declared (ISO)
    end: str
    employee_id: str
    graduation_year: int
    # A document type may appear more than once (e.g. marksheets).
    documents: tuple[DemoFile, ...] = ()
    expected_outcome: str = ""
    expected_codes: frozenset[str] = frozenset()

    @property
    def required_types(self) -> list[str]:
        return sorted({f.document_type for f in self.documents})


# --- document content (lines) -----------------------------------------------------------------


def _identity(name: str) -> list[str]:
    return [
        "INCOME TAX DEPARTMENT", "Permanent Account Number Card (specimen)",
        "PAN: ZZZZZ9999Z", f"Name: {name}", "Date of Birth: 12/04/1995",
    ]  # fmt: skip


def _letter(name: str, employer: str, employee_id: str, designation: str, joined: str,
            left: str, issued: str = "15 November 2025") -> list[str]:  # fmt: skip
    return [
        employer, f"Date: {issued}", "Experience Certificate",
        f"Employee Name: {name}", f"Employee ID: {employee_id}", f"Designation: {designation}",
        f"Date of Joining: {joined}", f"Last Working Day: {left}",
    ]  # fmt: skip


def _uan(name: str, employer: str, joined: str, left: str) -> list[str]:
    return [
        "EPFO Member Passbook (candidate-provided copy)", "Universal Account Number: 100200301234",
        f"Member Name: {name}", f"Establishment Name: {employer}",
        f"Date of Joining EPF: {joined}", f"Date of Exit EPF: {left}",
    ]  # fmt: skip


def _degree(name: str, year: int) -> list[str]:
    return [
        "Demo State University", "Degree Certificate", f"Name of the Candidate: {name}",
        "University: Demo State University", "Institution: Demo Institute of Technology",
        "Degree: Bachelor of Technology", "Branch: Computer Science",
        "Registration Number: DIT/2018/0001", f"Year of Passing: {year}",
    ]  # fmt: skip


def _relieving(name: str, employer: str, employee_id: str, designation: str, joined: str,
               left: str, issued: str = "31 October 2025") -> list[str]:  # fmt: skip
    return [
        employer, f"Date: {issued}", "Relieving Letter",
        f"Employee Name: {name}", f"Employee ID: {employee_id}", f"Designation: {designation}",
        f"Date of Joining: {joined}", f"Date of Relieving: {left}",
        "The employee has been relieved from the services of the company.",
    ]  # fmt: skip


def _payslip(name: str, employer: str, employee_id: str, designation: str,
             month: str) -> list[str]:  # fmt: skip
    return [
        "Payslip", f"Company Name: {employer}", f"Employee Name: {name}",
        f"Employee ID: {employee_id}", f"Designation: {designation}", f"Pay Period: {month}",
        "Basic Pay: 50,000.00", "Total Deductions: 6,000.00", "Net Pay: 44,000.00",
    ]  # fmt: skip


def _marksheet(name: str, semester: str, year: int) -> list[str]:
    return [
        "Statement of Marks", f"Name of the Student: {name}",
        "University: Demo State University", "Institution: Demo Institute of Technology",
        "Degree: Bachelor of Technology", "Branch: Computer Science",
        "Registration Number: DIT/2018/0001", f"Semester: {semester} (examination {year})",
        "SGPA: 8.4",
    ]  # fmt: skip


# --- file formats --------------------------------------------------------------------------------


def pdf(doc_type: str, stem: str, lines: list[str]) -> DemoFile:
    """A digital PDF with a text layer."""
    return DemoFile(doc_type, f"{stem}.pdf", synthetic_pdf([lines]), "application/pdf")


def photo(doc_type: str, stem: str, lines: list[str]) -> DemoFile:
    """A phone photo: slightly tilted, with sensor noise (PNG, no text layer)."""
    return DemoFile(doc_type, f"{stem}.png", to_png(render(lines, tilt=1.2, noise=4000)),
                    "image/png")  # fmt: skip


def jpeg_scan(doc_type: str, stem: str, lines: list[str]) -> DemoFile:
    """A flatbed scan saved as JPEG (no text layer)."""
    return DemoFile(doc_type, f"{stem}.jpg", to_jpeg(render(lines, noise=2500)), "image/jpeg")


def scanned_pdf(doc_type: str, stem: str, lines: list[str]) -> DemoFile:
    """An office-scanner PDF: the page is an image, there is no text layer."""
    return DemoFile(doc_type, f"{stem}.pdf", to_scanned_pdf([render(lines, tilt=-0.6)]),
                    "application/pdf")  # fmt: skip


# --- scenarios -----------------------------------------------------------------------------------

A_NAME, B_NAME, C_NAME = "Ananya Rao", "Rahul Mehta", "Divya Krishnan"
A_EMPLOYER_DECLARED = "BluePeak Software"
A_EMPLOYER_DOCUMENTS = "BluePeak Software Pvt Ltd"  # legal name on documents: a normalized match
B_EMPLOYER_DECLARED = "ABC Technologies"
B_EMPLOYER_DOCUMENTS = "ABC Technologies Pvt. Ltd."  # spec worked example: a normalized match
C_EMPLOYER_DECLARED = "Northwind Analytics"
C_EMPLOYER_DOCUMENTS = "Northwind Analytics Pvt Ltd"

SCENARIOS = (
    Scenario(
        key="A", candidate_name=A_NAME, email="ananya.rao.v2@synthetic-candidate.example.com",
        employer=A_EMPLOYER_DECLARED, designation="QA Engineer", start="2022-06-01",
        end="2025-10-31", employee_id="BP-2206", graduation_year=2022,
        documents=(
            pdf("EXPERIENCE_LETTER", "experience-letter",
                _letter(A_NAME, A_EMPLOYER_DOCUMENTS, "BP-2206", "QA Engineer", "01-06-2022",
                        "31-10-2025")),
            pdf("RELIEVING_LETTER", "relieving-letter",
                _relieving(A_NAME, A_EMPLOYER_DOCUMENTS, "BP-2206", "QA Engineer", "01-06-2022",
                           "31-10-2025")),
            pdf("PAYSLIP", "payslip-sep-2025",
                _payslip(A_NAME, A_EMPLOYER_DOCUMENTS, "BP-2206", "QA Engineer",
                         "September 2025")),
            pdf("DEGREE_CERTIFICATE", "degree-certificate", _degree(A_NAME, 2022)),
            pdf("MARKSHEET", "marksheet-semester-7", _marksheet(A_NAME, "VII", 2021)),
            pdf("MARKSHEET", "marksheet-semester-8", _marksheet(A_NAME, "VIII", 2022)),
        ),
        expected_outcome="NO_MISMATCH_DETECTED",
    ),
    Scenario(
        key="B", candidate_name=B_NAME, email="rahul.mehta.demo@synthetic-candidate.example.com",
        employer=B_EMPLOYER_DECLARED, designation="Senior QA Engineer", start="2022-01-01",
        end="2024-12-31", employee_id="EMP1234", graduation_year=2019,
        documents=(
            pdf("IDENTITY_DOCUMENT", "identity-document", _identity(B_NAME)),
            pdf("EXPERIENCE_LETTER", "experience-letter",
                _letter(B_NAME, B_EMPLOYER_DOCUMENTS, "EMP1234", "QA Engineer", "01-03-2022",
                        "30-11-2024")),
            pdf("UAN_EPFO_EVIDENCE", "uan-epfo-evidence",
                _uan(B_NAME, B_EMPLOYER_DOCUMENTS, "01-03-2022", "30-11-2024")),
            pdf("DEGREE_CERTIFICATE", "degree-certificate", _degree(B_NAME, 2019)),
        ),
        expected_outcome="REVIEW_REQUIRED",
        expected_codes=frozenset({
            "DESIGNATION_MISMATCH", "EMPLOYMENT_START_DATE_MISMATCH",
            "EMPLOYMENT_END_DATE_MISMATCH",
        }),
    ),
    Scenario(
        key="C", candidate_name=C_NAME,
        email="divya.krishnan.demo@synthetic-candidate.example.com",
        employer=C_EMPLOYER_DECLARED, designation="Data Analyst", start="2021-08-02",
        end="2025-03-31", employee_id="NW-4410", graduation_year=2021,
        documents=(
            photo("EXPERIENCE_LETTER", "experience-letter-phone-photo",
                  _letter(C_NAME, C_EMPLOYER_DOCUMENTS, "NW-4410", "Data Analyst", "02-08-2021",
                          "31-03-2025", issued="20 March 2025")),
            scanned_pdf("RELIEVING_LETTER", "relieving-letter-scanned",
                        _relieving(C_NAME, C_EMPLOYER_DOCUMENTS, "NW-4410", "Data Analyst",
                                   "02-08-2021", "31-03-2025", issued="31 March 2025")),
            jpeg_scan("PAYSLIP", "payslip-feb-2025-scan",
                      _payslip(C_NAME, C_EMPLOYER_DOCUMENTS, "NW-4410", "Data Analyst",
                               "February 2025")),
            jpeg_scan("DEGREE_CERTIFICATE", "degree-certificate-scan", _degree(C_NAME, 2021)),
        ),
        expected_outcome="NO_MISMATCH_DETECTED",
    ),
)  # fmt: skip


@dataclass
class ScenarioResult:
    key: str
    case_id: str
    case_reference: str
    outcome: str | None
    codes: list[str]
    skipped: bool = False


class _Api:
    """A browser-like client (own cookie jar) that sends the CSRF header on unsafe methods."""

    def __init__(self, client: Any, csrf_cookie: str) -> None:
        self.c, self.csrf = client, csrf_cookie

    def _h(self) -> dict[str, str]:
        token = self.c.cookies.get(self.csrf)
        return {"X-CSRF-Token": token} if token else {}

    def get(self, path: str) -> Any:
        r = self.c.get(f"/api/v1{path}")
        _ok(r, path)
        return r.json()

    def post(self, path: str, json: Any = None, files: Any = None, data: Any = None) -> Any:
        r = self.c.post(f"/api/v1{path}", json=json, files=files, data=data, headers=self._h())
        _ok(r, path)
        return r.json() if r.content else None

    def put(self, path: str, json: Any) -> Any:
        r = self.c.put(f"/api/v1{path}", json=json, headers=self._h())
        _ok(r, path)
        return r.json()


def _ok(r: Any, path: str) -> None:
    if r.status_code >= 400:
        raise RuntimeError(f"Demo step failed: {path} -> {r.status_code} {r.text[:300]}")


def run_scenario(
    app: Any, s: Scenario, password: str, *, hr_email: str = f"hr@{DEMO_TENANT}",
    analyst_email: str = f"analyst@{DEMO_TENANT}",
) -> ScenarioResult:  # fmt: skip
    from fastapi.testclient import TestClient  # development dependency (httpx)

    def staff(email: str) -> _Api:
        api = _Api(TestClient(app), "verifyai_csrf")
        api.post("/auth/login", {"email": email, "password": password})
        return api

    hr = staff(hr_email)
    found = hr.get(f"/candidates?q={s.email}")
    if any(i.get("email") == s.email for i in found.get("items", [])):
        return ScenarioResult(s.key, "", "", None, [], skipped=True)
    analyst = staff(analyst_email)
    analyst_id = analyst.get("/auth/me")["user"]["id"]
    cand = hr.post("/candidates", {
        "full_name": s.candidate_name, "email": s.email,
        "position": "QA Engineer (synthetic demo)", "department": "Quality Engineering",
        "location": "Bengaluru",
    })  # fmt: skip
    case = hr.post("/cases", {
        "candidate_id": cand["id"], "due_date": (date.today() + timedelta(days=14)).isoformat(),
        "required_evidence": s.required_types, "assigned_analyst_id": analyst_id,
    })  # fmt: skip
    hr.post(f"/cases/{case['id']}/invite")
    token = re.search(r"invitation/([A-Za-z0-9_-]+)", app.state.notifier.sent[-1].body)
    assert token is not None

    candidate = _Api(TestClient(app), "verifyai_candidate_csrf")
    candidate.post("/candidate/invitations/accept", {"token": token[1]})
    notice = candidate.get("/candidate/consent/notice")
    candidate.post("/candidate/consent", {
        "notice_version": notice["version"], "purpose": notice["purpose"], "accepted": True,
    })  # fmt: skip
    candidate.put("/candidate/profile", {
        "full_name": s.candidate_name, "date_of_birth": "1995-04-12",
        "phone": "+91 90000 00000", "address_line1": "1 Demo Street", "city": "Bengaluru",
        "state": "Karnataka", "postal_code": "560001", "country": "India",
        "uan": "100200301234",
    })  # fmt: skip
    employment = candidate.post("/candidate/employments", {
        "employer_name": s.employer, "employee_id": s.employee_id, "designation": s.designation,
        "start_date": s.start, "end_date": s.end, "location": "Bengaluru",
    })  # fmt: skip
    education = candidate.post("/candidate/educations", {
        "institution": "Demo Institute of Technology", "university": "Demo State University",
        "degree": "B.Tech", "specialization": "Computer Science",
        "registration_number": "DIT/2018/0001", "graduation_year": s.graduation_year,
    })  # fmt: skip
    candidate.post("/candidate/information/complete")
    for f in s.documents:
        link: dict[str, str] = {}
        if f.document_type in EMPLOYMENT_DOCUMENTS:
            link = {"employment_id": employment["id"]}
        elif f.document_type in EDUCATION_DOCUMENTS:
            link = {"education_id": education["id"]}
        name = f"demo-{s.key.lower()}-{f.filename}"
        candidate.post(
            "/candidate/documents", files={"file": (name, f.data, f.content_type)},
            data={"document_type": f.document_type, **link},
        )  # fmt: skip
    candidate.post("/candidate/submit")  # processing runs inline (process_documents_inline)

    cid = case["id"]
    for doc in analyst.get(f"/cases/{cid}/intelligence")["documents"]:
        detail = analyst.get(f"/cases/{cid}/documents/{doc['document_id']}/analysis")
        for f in detail["fields"]:
            if f["value"] is not None and f["review_status"] == "PENDING":
                analyst.post(f"/cases/{cid}/fields/{f['id']}/review",
                             {"action": "APPROVE", "expected_version": f["version"]})  # fmt: skip
    view = analyst.post(f"/cases/{cid}/extraction-review/complete")
    codes = sorted(d["code"] for d in view["run"]["discrepancies"])
    return ScenarioResult(s.key, cid, case["case_reference"], view["preliminary_outcome"], codes)


def run_all(settings: Any, password: str) -> list[ScenarioResult]:
    from verifyai.core.notifications import MemoryNotifier
    from verifyai.main import create_app

    # In-process: plain-HTTP test client, so cookies must not be marked Secure; inline processing.
    app = create_app(
        settings.model_copy(update={"cookie_secure": False, "process_documents_inline": True})
    )
    app.state.notifier = MemoryNotifier()
    return [run_scenario(app, s, password) for s in SCENARIOS]
