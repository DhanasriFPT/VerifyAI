"""Zoho People integration, Milestones 6-7: OCR + extraction, then the preliminary comparison,
for a Zoho-sourced case.

The existing local pipeline is reused unchanged: text layer / local OCR, then the configured AI
provider (the deterministic rule-based provider in tests), then human extraction review and the
deterministic comparison rules. OCR and extraction run in-process; processing a Zoho-sourced case
makes no call to Zoho."""

from __future__ import annotations

from typing import Any

import pytest

from tests import files
from tests.conftest import login
from tests.integration.test_candidate_portal import (
    EDUCATION,
    EMPLOYMENT,
    PROFILE,
    Portal,
    _token,
    accepted,
)
from tests.integration.test_cases import new_case, post
from tests.integration.test_document_intelligence import DOCS, analysis_of, by_name
from tests.integration.test_preliminary_comparison import UNIVERSITY_FIX, approve_all, complete
from tests.integration.test_zoho_employee_import import _import, _results, _setup
from tests.zoho_fake import FakeZoho, synthetic_employee
from verifyai.ai.language_policy import find_violations

pytestmark = pytest.mark.integration

RESUME = files.text_pdf([[
    "Synthetic Employee", "Curriculum Vitae", "Professional Summary",
    "Software engineer with experience in data pipelines.", "Work Experience",
    "Software Engineer", "Example Systems Pvt Ltd | Jul 2019 - Jun 2023",
    "Education", "Bachelor of Technology, Example State University, 2019", "Skills", "Python",
]])  # fmt: skip


def _submitted_zoho_case(
    zapp: Any, zclient: Any, make_tenant: Any, fake: FakeZoho, resume: bytes
) -> tuple[dict[str, Any], Any, Any]:
    """Zoho employee -> candidate -> case -> portal (information + documents) -> submitted."""
    t = make_tenant(("ADMIN", "HR_RECRUITER", "BGV_ANALYST"))
    fake.employees = [synthetic_employee(1)]
    hr = _setup(zclient, t)
    r = _import(hr, ["ZP-1001"])
    assert _results(r) == {"ZP-1001": "CREATED"}
    required = sorted([*DOCS, "RESUME"])
    case = new_case(hr, r.json()["items"][0]["candidate"]["id"], required_evidence=required,
                    assigned_analyst_id=str(t.user_id("BGV_ANALYST"))).json()  # fmt: skip
    assert post(hr, f"/api/v1/cases/{case['id']}/invite").status_code == 200

    portal = accepted(Portal(zclient(), case, t, _token(zapp)))
    assert portal.consent().status_code == 201
    assert portal.put("/profile", PROFILE).status_code == 200
    assert portal.post("/employments", EMPLOYMENT).status_code == 201
    assert portal.post("/educations", EDUCATION).status_code == 201
    assert portal.post("/information/complete").status_code == 200
    for doc_type, data in {**DOCS, "RESUME": resume}.items():
        assert portal.upload(doc_type, data, name=f"{doc_type.lower()}.pdf").status_code == 201
    zoho_calls_before = len(fake.requests)
    r = portal.post("/submit")
    assert r.status_code == 200, r.text
    # Submitting and processing did not call Zoho (documents are never sent there).
    assert len(fake.requests) == zoho_calls_before
    return case, t, login(zclient(), t.email("BGV_ANALYST"))


def test_zoho_case_documents_are_read_and_extracted_locally(
    zapp: Any, zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    case, _, analyst = _submitted_zoho_case(zapp, zclient, make_tenant, fake, RESUME)
    assert analyst.get(f"/api/v1/cases/{case['id']}").json()["status"] == "EXTRACTION_REVIEW"

    resume = analysis_of(analyst, case["id"], "RESUME")
    assert resume["analysis"]["ocr_status"] == "OK" and resume["analysis"]["provider"] == "mock"
    f = by_name(resume)
    assert f["employerName"]["normalized_value"] == "EXAMPLE SYSTEMS PVT LTD"
    assert f["designation"]["value"] == "Software Engineer"
    assert (f["startDate"]["normalized_value"], f["endDate"]["normalized_value"]) == (
        "2019-07", "2023-06",
    )  # fmt: skip
    assert f["degree"]["value"] == "Bachelor of Technology"
    assert f["university"]["normalized_value"] == "EXAMPLE STATE UNIVERSITY"
    assert f["graduationYear"]["normalized_value"] == "2019"
    # Confidence and provenance are stored for every value; resume values rank below labels.
    for name in ("employerName", "startDate", "degree", "graduationYear"):
        assert f[name]["confidence"] < 0.75 and f[name]["page"] == 1 and f[name]["evidence_text"]
        assert f[name]["review_status"] == "PENDING"  # a person reviews every value

    letter = by_name(analysis_of(analyst, case["id"], "EXPERIENCE_LETTER"))
    assert letter["startDate"]["normalized_value"] == "2019-07-01"
    assert letter["startDate"]["confidence"] > f["startDate"]["confidence"]
    identity = by_name(analysis_of(analyst, case["id"], "IDENTITY_DOCUMENT"))
    assert identity["dateOfBirth"]["normalized_value"] == "1995-04-12"


CONSISTENT_RESUME_EXCEPT_YEAR = files.text_pdf([[
    "Synthetic Candidate", "Curriculum Vitae", "Work Experience",
    "Software Engineer", "Example Systems Pvt Ltd | Jul 2019 - Jun 2023",
    "Education", "Bachelor of Technology, Example Institute of Technology, 2020",
]])  # fmt: skip


def test_zoho_case_comparison_reports_resume_and_name_differences(
    zapp: Any, zclient: Any, make_tenant: Any, fake: FakeZoho
) -> None:
    case, _, analyst = _submitted_zoho_case(
        zapp, zclient, make_tenant, fake, CONSISTENT_RESUME_EXCEPT_YEAR
    )
    cid = case["id"]
    # The analyst reviews every value; the letter's name is corrected to how it really reads.
    name_fix = {("EXPERIENCE_LETTER", "candidateName"): "Synthetic C Candidate"}
    approve_all(analyst, cid, {**UNIVERSITY_FIX, **name_fix})
    r = complete(analyst, cid)
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["case_status"] == "PRELIMINARY_REVIEW"
    assert view["preliminary_outcome"] == "REVIEW_REQUIRED"  # never a verdict
    assert view["run"]["ruleset_version"] == "prelim-rules-v2"

    found = {d["code"]: d for d in view["run"]["discrepancies"]}
    assert set(found) == {"GRADUATION_YEAR_MISMATCH", "NAME_VARIATION", "LOW_EXTRACTION_CONFIDENCE"}
    # The resume line "... | Jul 2019 - Jun 2023" reads with lower text confidence, so its
    # approved end date is flagged for a second look against the original (existing safety rule).
    low = found["LOW_EXTRACTION_CONFIDENCE"]
    assert low["impact"] == "REVIEW_REQUIRED" and "End date on the resume" in low["explanation"]
    year = found["GRADUATION_YEAR_MISMATCH"]
    assert year["impact"] == "REVIEW_REQUIRED"
    assert year["explanation"] == "Candidate declared “2019”; Resume shows “2020”."
    assert found["NAME_VARIATION"]["title"] == "Name appears in a different form"
    for d in found.values():
        assert find_violations(f"{d['title']} {d['explanation']}") == []

    # The resume is a column in the evidence matrix and agrees on the employment.
    emp = next(s for s in view["run"]["sections"] if s["key"].startswith("employment"))
    assert [c["label"] for c in emp["columns"]][-1] == "Resume"
    rows = {x["key"]: x for x in emp["rows"]}
    # Month-level resume dates match the declared days at month precision.
    assert rows["startDate"]["cells"][-1]["match"] == "NORMALIZED"
    assert rows["designation"]["result"] == "NO_MISMATCH_DETECTED"
    assert rows["designation"]["cells"][-1]["match"] == "EXACT"
    # Milestone 8: confidence per document value and a reason per check, via the API.
    assert rows["designation"]["cells"][0]["confidence"] is None  # declared value
    assert 0 < rows["designation"]["cells"][-1]["confidence"] < 0.75  # resume value
    assert rows["designation"]["reason"] == (
        "The document values agree with the candidate's declared value."
    )
    edu = next(s for s in view["run"]["sections"] if s["key"].startswith("education"))
    year = next(x for x in edu["rows"] if x["key"] == "graduationYear")
    assert year["reason"] == "Candidate declared “2019”; Resume shows “2020”."
