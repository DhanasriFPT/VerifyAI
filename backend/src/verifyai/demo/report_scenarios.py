"""Synthetic DEMO/TEST cases for the Reports page (development and demo environments only).

Twelve fictional candidates are driven through the real API in-process, exactly like the
Candidate A/B/C scenarios (``verifyai.demo.scenarios``): HR creates and invites, the candidate
consents, declares employment/education and uploads documents, the documents are analysed by the
configured (mock) AI and OCR, the analyst reviews every extracted value, the deterministic rules
produce the outcome, AI explanations are generated from discrepancy codes, and the analyst
generates the preliminary report (and approves some of them). Nothing is written directly to the
database, so every row - case, documents, extracted fields, comparison run, discrepancies,
explanations, reports, approvals and audit events - comes from the same code as real use.

Outcome mix (from the rules, never set by hand):

* NO_MISMATCH_DETECTED x4 - declarations and documents agree (N1 is the ABC Technologies example)
* REVIEW_REQUIRED x4 - end-date mismatch (TechNova example), graduation-year mismatch, a value
  read with low confidence (not treated as a mismatch), UAN/EPFO period difference
* INCOMPLETE x3 - an experience letter missing for a declared employer, a certificate with a
  missing page, an experience letter without the last working day
* one case left in AI_PROCESSING (submitted, documents queued, not yet analysed)

Every candidate is fictional and marked as DEMO/TEST data (position, department, email domain
``synthetic-candidate.example.com`` and the "DEMO / SYNTHETIC DOCUMENT" banner on every page).
Idempotent: a scenario whose candidate email already exists in the tenant is skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from verifyai.demo.scenarios import DEMO_TENANT, DemoFile, _Api, pdf

DEMO_LABEL = "DEMO/TEST DATA"
EMAIL_DOMAIN = "synthetic-candidate.example.com"
UNIVERSITY = "Demo State University"
INSTITUTION = "Demo Institute of Technology"


@dataclass(frozen=True)
class Emp:
    employer: str  # as declared by the candidate
    employee_id: str
    designation: str
    start: str  # ISO
    end: str


@dataclass(frozen=True)
class Edu:
    degree: str = "B.Tech"
    specialization: str = "Computer Science"
    graduation_year: int = 2020
    registration_number: str = "DIT/2016/0101"


@dataclass(frozen=True)
class Doc:
    file: DemoFile
    link: str | None = None  # "emp0", "emp1", "edu" or None (not linked to a declared entry)


@dataclass(frozen=True)
class ReportScenario:
    key: str
    name: str
    phone: str
    city: str
    state: str
    position: str
    employments: tuple[Emp, ...]
    education: Edu
    documents: tuple[Doc, ...]
    required: tuple[str, ...]
    expected_outcome: str | None  # None: left in processing
    expected_codes: frozenset[str] = frozenset()
    # What the analyst does after the comparison. None: nothing (report not generated).
    # "DRAFT": report generated, awaiting approval. A resolution type: every discrepancy gets
    # that decision, then the report is generated and approved.
    review: str | None = "DRAFT"
    process: bool = True
    summary: str = ""

    @property
    def email(self) -> str:
        first, last = self.name.lower().split(" ", 1)
        return f"{first}.{last.replace(' ', '')}.reportdemo@{EMAIL_DOMAIN}"


# --- document content (lines) -----------------------------------------------------------------


def _dmy(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}-{m}-{y}"


def resume(name: str, emps: tuple[Emp, ...], edu: Edu) -> list[str]:
    lines = ["Resume", f"Name: {name}", "Professional experience"]
    lines += [f"{e.employer}, {e.designation}, {e.start[:7]} to {e.end[:7]}" for e in emps]
    lines += ["Education", f"{edu.degree} {edu.specialization}, {INSTITUTION}"]
    return lines


def experience(name: str, employer: str, e: Emp, *, end: str | None = None,
               designation: str | None = None, with_end: bool = True) -> list[str]:  # fmt: skip
    lines = [
        employer, "Experience Certificate", f"Employee Name: {name}",
        f"Employee ID: {e.employee_id}", f"Designation: {designation or e.designation}",
        f"Date of Joining: {_dmy(e.start)}",
    ]  # fmt: skip
    if with_end:
        lines.append(f"Last Working Day: {_dmy(end or e.end)}")
    return lines


def smudged_experience(name: str, employer: str, e: Emp) -> list[str]:
    """A letter whose service-period line was badly reproduced (garbled characters around it):
    the dates are still legible, but they are read with low confidence."""
    return [
        employer, "Experience Certificate", f"Employee Name: {name}",
        f"Employee ID: {e.employee_id}", f"Designation: {e.designation}",
        f"Service: from {_dmy(e.start)} to {_dmy(e.end)} ~~ ## ||",
    ]  # fmt: skip


def relieving(name: str, employer: str, e: Emp) -> list[str]:
    return [
        employer, "Relieving Letter", f"Employee Name: {name}", f"Employee ID: {e.employee_id}",
        f"Designation: {e.designation}", f"Date of Joining: {_dmy(e.start)}",
        f"Date of Relieving: {_dmy(e.end)}",
        "The employee has been relieved from the services of the company.",
    ]  # fmt: skip


def payslip(name: str, employer: str, e: Emp, month: str) -> list[str]:
    return [
        "Payslip", f"Company Name: {employer}", f"Employee Name: {name}",
        f"Employee ID: {e.employee_id}", f"Designation: {e.designation}", f"Pay Period: {month}",
        "Basic Pay: 60,000.00", "Total Deductions: 7,200.00", "Net Pay: 52,800.00",
    ]  # fmt: skip


def uan(name: str, employer: str, joined: str, left: str) -> list[str]:
    return [
        "EPFO Member Passbook (candidate-provided copy)", "Universal Account Number: 100200309876",
        f"Member Name: {name}", f"Establishment Name: {employer}",
        f"Date of Joining EPF: {_dmy(joined)}", f"Date of Exit EPF: {_dmy(left)}",
    ]  # fmt: skip


def degree(name: str, edu: Edu, year: int | None = None, *, pages_of: int | None = None
           ) -> list[str]:  # fmt: skip
    lines = [
        UNIVERSITY, "Degree Certificate", f"Name of the Candidate: {name}",
        f"University: {UNIVERSITY}", f"Institution: {INSTITUTION}",
        "Degree: Bachelor of Technology", f"Branch: {edu.specialization}",
        f"Registration Number: {edu.registration_number}",
        f"Year of Passing: {year or edu.graduation_year}",
    ]  # fmt: skip
    if pages_of:
        lines.append(f"Page 1 of {pages_of}")
    return lines


def marksheet(name: str, edu: Edu, semester: str) -> list[str]:
    return [
        "Statement of Marks", f"Name of the Student: {name}", f"University: {UNIVERSITY}",
        f"Institution: {INSTITUTION}", "Degree: Bachelor of Technology",
        f"Branch: {edu.specialization}", f"Registration Number: {edu.registration_number}",
        f"Semester: {semester}", "SGPA: 8.1",
    ]  # fmt: skip


def _file(doc_type: str, key: str, stem: str, lines: list[str]) -> DemoFile:
    return pdf(doc_type, f"reportdemo-{key.lower()}-{stem}", lines)


# --- scenarios -----------------------------------------------------------------------------------

_POS = f"Software Engineer ({DEMO_LABEL})"
_STD = ("RESUME", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE")


def _n1() -> ReportScenario:
    name = "Aarav Sharma"
    e = Emp("ABC Technologies", "ABC-2101", "Software Engineer", "2021-01-04", "2023-12-29")
    ed = Edu(graduation_year=2020)
    org = "ABC Technologies Pvt. Ltd."
    return ReportScenario(
        key="N1", name=name, phone="+91 90000 10001", city="Bengaluru", state="Karnataka",
        position=_POS, employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "N1", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "N1", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("PAYSLIP", "N1", "payslip-nov-2023",
                      payslip(name, org, e, "November 2023")), "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "N1", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=(*_STD, "PAYSLIP"), expected_outcome="NO_MISMATCH_DETECTED",
        review="NO_MATERIAL_DIFFERENCE",
        summary="ABC Technologies, Jan 2021 - Dec 2023; letter agrees with the declaration",
    )  # fmt: skip


def _n2() -> ReportScenario:
    name = "Meghna Iyer"
    e = Emp("Saffron Peak Software", "SPS-0419", "Business Analyst", "2019-04-01", "2023-03-31")
    ed = Edu(specialization="Information Technology", graduation_year=2018,
             registration_number="DIT/2014/0457")  # fmt: skip
    org = "Saffron Peak Software Pvt Ltd"
    return ReportScenario(
        key="N2", name=name, phone="+91 90000 10002", city="Chennai", state="Tamil Nadu",
        position=f"Business Analyst ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "N2", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "N2", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("UAN_EPFO_EVIDENCE", "N2", "uan-evidence", uan(name, org, e.start, e.end)),
                "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "N2", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=(*_STD, "UAN_EPFO_EVIDENCE"), expected_outcome="NO_MISMATCH_DETECTED",
        review="NO_MATERIAL_DIFFERENCE",
        summary="Candidate-provided UAN evidence agrees with the declared employment",
    )  # fmt: skip


def _n3() -> ReportScenario:
    name = "Kiran Patil"
    e = Emp("Riverbend Infotech", "RBI-7731", "Data Engineer", "2020-09-14", "2024-08-30")
    ed = Edu(graduation_year=2020, registration_number="DIT/2016/0388")
    org = "Riverbend Infotech Pvt Ltd"
    return ReportScenario(
        key="N3", name=name, phone="+91 90000 10003", city="Pune", state="Maharashtra",
        position=f"Data Engineer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "N3", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "N3", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("RELIEVING_LETTER", "N3", "relieving-letter", relieving(name, org, e)),
                "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "N3", "degree-certificate", degree(name, ed)), "edu"),
            Doc(_file("MARKSHEET", "N3", "marksheet-semester-8", marksheet(name, ed, "VIII")),
                "edu"),
        ),
        required=(*_STD, "RELIEVING_LETTER"), expected_outcome="NO_MISMATCH_DETECTED",
        summary="Experience and relieving letters agree; report awaiting analyst approval",
    )  # fmt: skip


def _n4() -> ReportScenario:
    name = "Sameer Qureshi"
    e0 = Emp("Lumen Grid Analytics", "LGA-1802", "Associate Engineer", "2018-07-02", "2020-12-31")
    e1 = Emp("Northstar Cloudworks", "NSC-2101", "Software Engineer", "2021-01-18", "2024-06-28")
    ed = Edu(graduation_year=2018, registration_number="DIT/2014/0212")
    return ReportScenario(
        key="N4", name=name, phone="+91 90000 10004", city="Hyderabad", state="Telangana",
        position=_POS, employments=(e0, e1), education=ed,
        documents=(
            Doc(_file("RESUME", "N4", "resume", resume(name, (e0, e1), ed))),
            Doc(_file("EXPERIENCE_LETTER", "N4", "experience-letter-lumen-grid",
                      experience(name, "Lumen Grid Analytics Pvt Ltd", e0)), "emp0"),
            Doc(_file("EXPERIENCE_LETTER", "N4", "experience-letter-northstar",
                      experience(name, "Northstar Cloudworks Pvt Ltd", e1)), "emp1"),
            Doc(_file("DEGREE_CERTIFICATE", "N4", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=_STD, expected_outcome="NO_MISMATCH_DETECTED",
        summary="Two employers, both letters agree; report awaiting analyst approval",
    )  # fmt: skip


def _r1() -> ReportScenario:
    name = "Vivek Menon"
    e = Emp("TechNova Solutions", "TNS-2001", "Senior Developer", "2020-01-06", "2023-12-29")
    ed = Edu(graduation_year=2019, registration_number="DIT/2015/0921")
    org = "TechNova Solutions Pvt Ltd"
    return ReportScenario(
        key="R1", name=name, phone="+91 90000 10005", city="Kochi", state="Kerala",
        position=f"Senior Developer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "R1", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "R1", "experience-letter",
                      experience(name, org, e, end="2023-06-30")), "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "R1", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=_STD, expected_outcome="REVIEW_REQUIRED",
        expected_codes=frozenset({"EMPLOYMENT_END_DATE_MISMATCH"}),
        review="REQUIRES_AUTHORITATIVE_VERIFICATION",
        summary="Declared Dec 2023, experience letter shows Jun 2023 (end date differs)",
    )  # fmt: skip


def _r2() -> ReportScenario:
    name = "Pooja Bhat"
    e = Emp("Orchid Lane Systems", "OLS-2207", "QA Engineer", "2022-07-11", "2025-05-30")
    ed = Edu(graduation_year=2021, registration_number="DIT/2017/0640")
    org = "Orchid Lane Systems Pvt Ltd"
    return ReportScenario(
        key="R2", name=name, phone="+91 90000 10006", city="Mysuru", state="Karnataka",
        position=f"QA Engineer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "R2", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "R2", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "R2", "degree-certificate",
                      degree(name, ed, year=2022)), "edu"),
        ),
        required=_STD, expected_outcome="REVIEW_REQUIRED",
        expected_codes=frozenset({"GRADUATION_YEAR_MISMATCH"}),
        summary="Declared B.Tech 2021, certificate shows 2022 (graduation year differs)",
    )  # fmt: skip


def _r3() -> ReportScenario:
    name = "Rohit Varghese"
    e = Emp("Kestrel Data Labs", "KDL-1910", "Analytics Engineer", "2019-10-07", "2023-09-29")
    ed = Edu(graduation_year=2019, registration_number="DIT/2015/0777")
    org = "Kestrel Data Labs Pvt Ltd"
    return ReportScenario(
        key="R3", name=name, phone="+91 90000 10007", city="Thiruvananthapuram", state="Kerala",
        position=f"Analytics Engineer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "R3", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "R3", "experience-letter-smudged",
                      smudged_experience(name, org, e)), "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "R3", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=_STD, expected_outcome="REVIEW_REQUIRED",
        expected_codes=frozenset({"LOW_EXTRACTION_CONFIDENCE"}),
        summary="Service dates read with low confidence: checked by a person, not a mismatch",
    )  # fmt: skip


def _r4() -> ReportScenario:
    name = "Nisha Agarwal"
    e = Emp("Meadow Byte Technologies", "MBT-2008", "Cloud Engineer", "2020-08-03", "2024-02-29")
    ed = Edu(specialization="Information Technology", graduation_year=2020,
             registration_number="DIT/2016/0533")  # fmt: skip
    org = "Meadow Byte Technologies Pvt Ltd"
    return ReportScenario(
        key="R4", name=name, phone="+91 90000 10008", city="Jaipur", state="Rajasthan",
        position=f"Cloud Engineer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "R4", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "R4", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("UAN_EPFO_EVIDENCE", "R4", "uan-evidence",
                      uan(name, org, e.start, "2023-10-31")), "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "R4", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=(*_STD, "UAN_EPFO_EVIDENCE"), expected_outcome="REVIEW_REQUIRED",
        expected_codes=frozenset({"UAN_PERIOD_MISMATCH"}),
        summary="Candidate-provided UAN evidence shows an earlier exit date than declared",
    )  # fmt: skip


def _i1() -> ReportScenario:
    name = "Arjun Nambiar"
    e0 = Emp("Orchid Lane Systems", "OLS-1706", "Junior Developer", "2017-06-12", "2019-11-29")
    e1 = Emp("Kestrel Data Labs", "KDL-1912", "Software Engineer", "2019-12-16", "2024-03-29")
    ed = Edu(graduation_year=2017, registration_number="DIT/2013/0119")
    return ReportScenario(
        key="I1", name=name, phone="+91 90000 10009", city="Kozhikode", state="Kerala",
        position=_POS, employments=(e0, e1), education=ed,
        documents=(
            Doc(_file("RESUME", "I1", "resume", resume(name, (e0, e1), ed))),
            Doc(_file("EXPERIENCE_LETTER", "I1", "experience-letter-orchid-lane",
                      experience(name, "Orchid Lane Systems Pvt Ltd", e0)), "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "I1", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=_STD, expected_outcome="INCOMPLETE",
        expected_codes=frozenset({"MISSING_DOCUMENT"}),
        review="INSUFFICIENT_EVIDENCE",
        summary="Resume lists Kestrel Data Labs but no experience letter was provided for it",
    )  # fmt: skip


def _i2() -> ReportScenario:
    name = "Fatima Sheikh"
    e = Emp("Northstar Cloudworks", "NSC-2203", "Support Engineer", "2022-03-07", "2025-01-31")
    ed = Edu(specialization="Electronics", graduation_year=2021,
             registration_number="DIT/2017/0802")  # fmt: skip
    org = "Northstar Cloudworks Pvt Ltd"
    return ReportScenario(
        key="I2", name=name, phone="+91 90000 10010", city="Lucknow", state="Uttar Pradesh",
        position=f"Support Engineer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "I2", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "I2", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "I2", "degree-certificate-page-1-only",
                      degree(name, ed, pages_of=2)), "edu"),
        ),
        required=_STD, expected_outcome="INCOMPLETE",
        expected_codes=frozenset({"LOW_EXTRACTION_CONFIDENCE"}),
        summary="Degree certificate upload has page 1 of 2 only",
    )  # fmt: skip


def _i3() -> ReportScenario:
    name = "Harish Gowda"
    e = Emp("Saffron Peak Software", "SPS-2105", "DevOps Engineer", "2021-05-03", "2024-11-29")
    ed = Edu(graduation_year=2020, registration_number="DIT/2016/0675")
    org = "Saffron Peak Software Pvt Ltd"
    return ReportScenario(
        key="I3", name=name, phone="+91 90000 10011", city="Mangaluru", state="Karnataka",
        position=f"DevOps Engineer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "I3", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "I3", "experience-letter-no-end-date",
                      experience(name, org, e, with_end=False)), "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "I3", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=_STD, expected_outcome="INCOMPLETE",
        expected_codes=frozenset({"MISSING_FIELD"}),
        summary="Experience letter does not state the last working day",
    )  # fmt: skip


def _p1() -> ReportScenario:
    name = "Tanvi Deshpande"
    e = Emp("Riverbend Infotech", "RBI-2309", "Product Designer", "2023-09-04", "2025-07-31")
    ed = Edu(specialization="Information Technology", graduation_year=2023,
             registration_number="DIT/2019/0333")  # fmt: skip
    org = "Riverbend Infotech Pvt Ltd"
    return ReportScenario(
        key="P1", name=name, phone="+91 90000 10012", city="Nagpur", state="Maharashtra",
        position=f"Product Designer ({DEMO_LABEL})", employments=(e,), education=ed,
        documents=(
            Doc(_file("RESUME", "P1", "resume", resume(name, (e,), ed))),
            Doc(_file("EXPERIENCE_LETTER", "P1", "experience-letter", experience(name, org, e)),
                "emp0"),
            Doc(_file("DEGREE_CERTIFICATE", "P1", "degree-certificate", degree(name, ed)), "edu"),
        ),
        required=_STD, expected_outcome=None, review=None, process=False,
        summary="Submitted; documents queued for AI processing",
    )  # fmt: skip


REPORT_SCENARIOS: tuple[ReportScenario, ...] = (
    _n1(), _n2(), _n3(), _n4(), _r1(), _r2(), _r3(), _r4(), _i1(), _i2(), _i3(), _p1(),
)  # fmt: skip


# --- runner --------------------------------------------------------------------------------------


@dataclass
class ReportScenarioResult:
    key: str
    candidate: str
    case_id: str = ""
    case_reference: str = ""
    status: str = ""
    outcome: str | None = None
    codes: list[str] = field(default_factory=list)
    report: str | None = None  # DRAFT / APPROVED
    skipped: bool = False


def check(s: ReportScenario, r: ReportScenarioResult) -> list[str]:
    """Differences between the expected and the actual result (empty when as designed)."""
    problems: list[str] = []
    if r.skipped:
        return problems
    if r.outcome != s.expected_outcome:
        problems.append(f"outcome {r.outcome} (expected {s.expected_outcome})")
    if set(r.codes) != s.expected_codes:
        problems.append(f"findings {sorted(set(r.codes))} (expected {sorted(s.expected_codes)})")
    return problems


NOTES = {
    "NO_MATERIAL_DIFFERENCE": "Synthetic demo review: no difference needs follow-up here.",
    "REQUIRES_AUTHORITATIVE_VERIFICATION": (
        "Synthetic demo review: confirm the employment dates directly with the employer or an "
        "authorised BGV provider."
    ),
    "INSUFFICIENT_EVIDENCE": (
        "Synthetic demo review: the experience letter for this employer is still needed."
    ),
}


def staff_sessions(app: Any, password: str, hr_email: str = f"hr@{DEMO_TENANT}",
                   analyst_email: str = f"analyst@{DEMO_TENANT}") -> tuple[_Api, _Api]:  # fmt: skip
    """Signed-in HR and analyst clients. Reused across scenarios so the seed stays well inside
    the login rate limit."""
    from fastapi.testclient import TestClient  # development dependency (httpx)

    def staff(email: str) -> _Api:
        api = _Api(TestClient(app), "verifyai_csrf")
        api.post("/auth/login", {"email": email, "password": password})
        return api

    return staff(hr_email), staff(analyst_email)


def run_report_scenario(
    app: Any, s: ReportScenario, password: str, *, hr_email: str = f"hr@{DEMO_TENANT}",
    analyst_email: str = f"analyst@{DEMO_TENANT}", sessions: tuple[_Api, _Api] | None = None,
) -> ReportScenarioResult:  # fmt: skip
    from fastapi.testclient import TestClient  # development dependency (httpx)

    result = ReportScenarioResult(s.key, s.name)
    hr, analyst = sessions or staff_sessions(app, password, hr_email, analyst_email)
    found = hr.get(f"/candidates?q={s.email}")
    if any(i.get("email") == s.email for i in found.get("items", [])):
        result.skipped = True
        return result
    analyst_id = analyst.get("/auth/me")["user"]["id"]
    cand = hr.post("/candidates", {
        "full_name": s.name, "email": s.email, "position": s.position,
        "department": f"Engineering ({DEMO_LABEL})", "location": s.city,
    })  # fmt: skip
    case = hr.post("/cases", {
        "candidate_id": cand["id"], "due_date": (date.today() + timedelta(days=14)).isoformat(),
        "required_evidence": sorted(s.required), "assigned_analyst_id": analyst_id,
    })  # fmt: skip
    cid = case["id"]
    result.case_id, result.case_reference = cid, case["case_reference"]
    hr.post(f"/cases/{cid}/invite")
    token = re.search(r"invitation/([A-Za-z0-9_-]+)", app.state.notifier.sent[-1].body)
    assert token is not None

    candidate = _Api(TestClient(app), "verifyai_candidate_csrf")
    candidate.post("/candidate/invitations/accept", {"token": token[1]})
    notice = candidate.get("/candidate/consent/notice")
    candidate.post("/candidate/consent", {
        "notice_version": notice["version"], "purpose": notice["purpose"], "accepted": True,
    })  # fmt: skip
    candidate.put("/candidate/profile", {
        "full_name": s.name, "date_of_birth": "1996-03-15", "phone": s.phone,
        "address_line1": "1 Demo Street (synthetic address)", "city": s.city, "state": s.state,
        "postal_code": "560001", "country": "India", "uan": "100200309876",
    })  # fmt: skip
    links: dict[str, str] = {}
    for i, e in enumerate(s.employments):
        emp = candidate.post("/candidate/employments", {
            "employer_name": e.employer, "employee_id": e.employee_id,
            "designation": e.designation, "start_date": e.start, "end_date": e.end,
            "location": s.city,
        })  # fmt: skip
        links[f"emp{i}"] = emp["id"]
    edu = candidate.post("/candidate/educations", {
        "institution": INSTITUTION, "university": UNIVERSITY, "degree": s.education.degree,
        "specialization": s.education.specialization,
        "registration_number": s.education.registration_number,
        "graduation_year": s.education.graduation_year,
    })  # fmt: skip
    links["edu"] = edu["id"]
    candidate.post("/candidate/information/complete")
    for d in s.documents:
        link: dict[str, str] = {}
        if d.link and d.link.startswith("emp"):
            link = {"employment_id": links[d.link]}
        elif d.link == "edu":
            link = {"education_id": links["edu"]}
        f = d.file
        candidate.post(
            "/candidate/documents", files={"file": (f.filename, f.data, f.content_type)},
            data={"document_type": f.document_type, **link},
        )  # fmt: skip
    candidate.post("/candidate/submit")  # processing runs inline when the app is configured so
    if not s.process:
        result.status = analyst.get(f"/cases/{cid}")["status"]
        return result

    for doc in analyst.get(f"/cases/{cid}/intelligence")["documents"]:
        detail = analyst.get(f"/cases/{cid}/documents/{doc['document_id']}/analysis")
        for fld in detail["fields"]:
            if fld["value"] is not None and fld["review_status"] == "PENDING":
                analyst.post(f"/cases/{cid}/fields/{fld['id']}/review",
                             {"action": "APPROVE", "expected_version": fld["version"]})  # fmt: skip
    view = analyst.post(f"/cases/{cid}/extraction-review/complete")
    discrepancies = view["run"]["discrepancies"]
    result.outcome = view["preliminary_outcome"]
    result.codes = sorted(d["code"] for d in discrepancies)
    if discrepancies:
        analyst.post(f"/cases/{cid}/preliminary-review/explanations")
    if s.review is not None and s.review != "DRAFT":
        for d in discrepancies:
            analyst.post(f"/cases/{cid}/discrepancies/{d['id']}/resolutions", {
                "resolution": s.review, "note": NOTES[s.review], "expected_version": 0,
            })  # fmt: skip
    if s.review is not None:
        report = analyst.post(f"/cases/{cid}/report")["report"]
        result.report = report["status"]
        if s.review != "DRAFT":
            approved = analyst.post(f"/cases/{cid}/report/{report['id']}/approve", {
                "content_sha256": report["content_sha256"], "confirm": True,
            })  # fmt: skip
            result.report = approved["report"]["status"]
    result.status = analyst.get(f"/cases/{cid}")["status"]
    return result


def run_all_reports(settings: Any, password: str) -> list[ReportScenarioResult]:
    from verifyai.core.notifications import MemoryNotifier
    from verifyai.main import create_app

    def build(inline: bool) -> Any:
        # In-process: plain-HTTP test client, so cookies must not be marked Secure.
        app = create_app(settings.model_copy(
            update={"cookie_secure": False, "process_documents_inline": inline}
        ))  # fmt: skip
        app.state.notifier = MemoryNotifier()
        return app

    apps = {True: build(True), False: build(False)}
    sessions: dict[bool, tuple[_Api, _Api]] = {}
    results = []
    for s in REPORT_SCENARIOS:
        app = apps[s.process]
        if s.process not in sessions:
            sessions[s.process] = staff_sessions(app, password)
        results.append(run_report_scenario(app, s, password, sessions=sessions[s.process]))
    return results
