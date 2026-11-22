"""Synthetic DEMO/TEST candidate links - one per link state (development only).

* ACTIVE - generated and not used yet (open it to see the welcome page)
* EXPIRED - generated, then its expiry moved into the past (simulates 7 days passing; the only
  direct database write, made with the schema-owner connection on this demo row)
* REVOKED - generated, then revoked by HR
* USED - generated, opened by the candidate, who consented, entered details, uploaded documents
  and submitted (the link is now closed)

Everything else goes through the real API in-process (HR generates/revokes; the candidate uses
the link). Idempotent: a scenario whose candidate email already exists is skipped. Candidates are
fictional and marked DEMO/TEST DATA.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from verifyai.demo.report_scenarios import (
    DEMO_LABEL,
    EMAIL_DOMAIN,
    INSTITUTION,
    UNIVERSITY,
    Edu,
    Emp,
    _file,
    degree,
    experience,
    resume,
    staff_sessions,
)
from verifyai.demo.scenarios import _Api

TOKEN_IN_URL = re.compile(r"/candidate/invite/([A-Za-z0-9_-]+)$")
REQUIRED = ("RESUME", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE")


@dataclass(frozen=True)
class LinkScenario:
    key: str
    name: str
    state: str  # ACTIVE / EXPIRED / REVOKED / USED

    @property
    def email(self) -> str:
        first, last = self.name.lower().split(" ", 1)
        return f"{first}.{last.replace(' ', '')}.linkdemo@{EMAIL_DOMAIN}"


LINK_SCENARIOS = (
    LinkScenario("L1", "Ishita Kulkarni", "ACTIVE"),
    LinkScenario("L2", "Manav Chopra", "EXPIRED"),
    LinkScenario("L3", "Sneha Rajan", "REVOKED"),
    LinkScenario("L4", "Yusuf Ansari", "USED"),
)


@dataclass
class LinkResult:
    key: str
    name: str
    state: str
    case_reference: str = ""
    url: str = ""
    link_status: str = ""  # as HR now sees it
    candidate_check: str = ""  # what the candidate start page is told
    skipped: bool = False


def _submit_as_candidate(app: Any, token: str, name: str) -> None:
    from fastapi.testclient import TestClient

    c = _Api(TestClient(app), "verifyai_candidate_csrf")
    c.post("/candidate/invitations/accept", {"token": token})
    notice = c.get("/candidate/consent/notice")
    c.post("/candidate/consent", {
        "notice_version": notice["version"], "purpose": notice["purpose"], "accepted": True,
    })  # fmt: skip
    c.put("/candidate/profile", {
        "full_name": name, "date_of_birth": "1997-06-21", "phone": "+91 90000 20004",
        "address_line1": "4 Demo Street (synthetic address)", "city": "Pune",
        "state": "Maharashtra", "postal_code": "411001", "country": "India",
    })  # fmt: skip
    e = Emp("Kestrel Data Labs", "KDL-2201", "Software Engineer", "2022-01-10", "2025-06-30")
    ed = Edu(graduation_year=2021, registration_number="DIT/2017/0444")
    emp = c.post("/candidate/employments", {
        "employer_name": e.employer, "employee_id": e.employee_id, "designation": e.designation,
        "start_date": e.start, "end_date": e.end, "location": "Pune",
    })  # fmt: skip
    edu = c.post("/candidate/educations", {
        "institution": INSTITUTION, "university": UNIVERSITY, "degree": ed.degree,
        "specialization": ed.specialization, "registration_number": ed.registration_number,
        "graduation_year": ed.graduation_year,
    })  # fmt: skip
    c.post("/candidate/information/complete")
    docs: tuple[tuple[Any, dict[str, str]], ...] = (
        (_file("RESUME", "L4", "resume", resume(name, (e,), ed)), {}),
        (_file("EXPERIENCE_LETTER", "L4", "experience-letter",
               experience(name, "Kestrel Data Labs Pvt Ltd", e)), {"employment_id": emp["id"]}),
        (_file("DEGREE_CERTIFICATE", "L4", "degree-certificate", degree(name, ed)),
         {"education_id": edu["id"]}),
    )  # fmt: skip
    for f, link in docs:
        c.post("/candidate/documents", files={"file": (f.filename, f.data, f.content_type)},
               data={"document_type": f.document_type, **link})  # fmt: skip
    c.post("/candidate/submit")


def _expire(migration_url: str, case_id: str) -> None:
    """Demo only: move the link's expiry into the past, as if 7 days had passed."""
    from sqlalchemy import create_engine, text

    engine = create_engine(migration_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE case_invitations SET expires_at = :t "
                "WHERE case_id = :c AND status = 'ACTIVE'"
            ),
            {"t": datetime.now(UTC) - timedelta(days=1), "c": case_id},
        )
    engine.dispose()


def run_link_scenarios(settings: Any, password: str, migration_url: str) -> list[LinkResult]:
    from fastapi.testclient import TestClient

    from verifyai.core.notifications import MemoryNotifier
    from verifyai.main import create_app

    app = create_app(
        settings.model_copy(update={"cookie_secure": False, "process_documents_inline": False})
    )
    app.state.notifier = MemoryNotifier()
    hr, analyst = staff_sessions(app, password)
    analyst_id = analyst.get("/auth/me")["user"]["id"]
    anon = TestClient(app)
    results = []
    for s in LINK_SCENARIOS:
        r = LinkResult(s.key, s.name, s.state)
        found = hr.get(f"/candidates?q={s.email}")
        if any(i.get("email") == s.email for i in found.get("items", [])):
            r.skipped = True
            results.append(r)
            continue
        cand = hr.post("/candidates", {
            "full_name": s.name, "email": s.email, "position": f"Software Engineer ({DEMO_LABEL})",
            "department": f"Engineering ({DEMO_LABEL})", "location": "Pune",
        })  # fmt: skip
        case = hr.post("/cases", {
            "candidate_id": cand["id"],
            "due_date": (date.today() + timedelta(days=14)).isoformat(),
            "required_evidence": sorted(REQUIRED), "assigned_analyst_id": analyst_id,
        })  # fmt: skip
        r.case_reference = case["case_reference"]
        link = hr.post(f"/cases/{case['id']}/invitation-link")
        r.url = link["invitation_url"]
        m = TOKEN_IN_URL.search(r.url)
        assert m is not None
        token = m.group(1)
        if s.state == "REVOKED":
            hr.post(f"/cases/{case['id']}/invitation-link/revoke")
        elif s.state == "EXPIRED":
            _expire(migration_url, case["id"])
        elif s.state == "USED":
            _submit_as_candidate(app, token, s.name)
        check = anon.post("/api/v1/candidate/invitations/status", json={"token": token}).json()
        r.candidate_check = check["state"]
        r.link_status = hr.get(f"/cases/{case['id']}/invitation-link")["status"]
        results.append(r)
    return results
