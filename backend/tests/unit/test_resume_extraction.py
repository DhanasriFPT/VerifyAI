"""Resume extraction rules (Zoho Milestone 6): most recent employment and first education entry,
only when clearly structured; anything ambiguous stays null. Synthetic text only."""

from __future__ import annotations

from typing import Any

from verifyai.ai.base import UNTRUSTED_CLOSE, UNTRUSTED_OPEN, AIRequest, AITask
from verifyai.modules.intelligence import mock_handlers as h

FIELDS = ["candidateName", "dateOfBirth", "employerName", "designation", "startDate", "endDate",
          "degree", "university", "institution", "graduationYear"]  # fmt: skip


def _request(lines: list[str], document_class: str = "RESUME") -> AIRequest:
    nonce = "n0nce"
    body = "\n".join([h.page_marker(1, nonce), *lines])
    return AIRequest(
        task=AITask.EXTRACT_FIELDS,
        prompt_version="doc-extract-v1",
        instructions="",
        structured_input={"nonce": nonce, "document_class": document_class, "fields": FIELDS},
        untrusted_content=f"{UNTRUSTED_OPEN}{body}{UNTRUSTED_CLOSE}",
    )


def _extract(lines: list[str], document_class: str = "RESUME") -> dict[str, Any]:
    out = h.extract(_request(lines, document_class))["fields"]
    return {f["field_name"]: f for f in out}


def _values(fields: dict[str, Any]) -> dict[str, Any]:
    return {k: v["value"] for k, v in fields.items() if v["value"] is not None}


def test_most_recent_role_and_education_with_lower_confidence() -> None:
    f = _extract([
        "Priya Sharma", "Date of Birth: 12/04/1998", "Work Experience", "Senior Software Engineer",
        "ABC Technologies Pvt Ltd | Jan 2021 - Dec 2023", "Built data pipelines for analytics",
        "Northwind Pvt Ltd, Software Engineer, Jun 2019 - Dec 2020", "Education",
        "Bachelor of Technology in Computer Science, ABC University, 2019", "Skills", "Python",
    ])  # fmt: skip
    assert _values(f) == {
        "candidateName": "Priya Sharma",
        "dateOfBirth": "12/04/1998",
        "employerName": "ABC Technologies Pvt Ltd",
        "designation": "Senior Software Engineer",
        "startDate": "Jan 2021",
        "endDate": "Dec 2023",
        "degree": "Bachelor of Technology",
        "university": "ABC University",
        "graduationYear": "2019",
    }
    for name in ("employerName", "startDate", "degree", "graduationYear"):
        assert f[name]["confidence"] == h.RESUME_CONFIDENCE and f[name]["page"] == 1
        assert f[name]["value"] in f[name]["evidence_text"]  # grounded in the source line
    assert f["dateOfBirth"]["confidence"] == 0.95  # an explicit label is stronger


def test_title_at_company_and_month_year_dates() -> None:
    f = _extract([
        "Experience", "Data Analyst at Contoso Solutions", "03/2020 - Present",
        "Education", "MBA (Finance), Example University, 2018",
    ])  # fmt: skip
    v = _values(f)
    assert (v["employerName"], v["designation"], v["startDate"]) == (
        "Contoso Solutions", "Data Analyst", "03/2020",
    )  # fmt: skip
    assert "endDate" not in v  # "Present" is not a date
    assert (v["degree"], v["university"], v["graduationYear"]) == (
        "MBA",
        "Example University",
        "2018",
    )


def test_nothing_is_guessed_from_unstructured_or_imprecise_text() -> None:
    f = _extract([
        "Kavya Menon", "Professional Summary",
        "Senior engineer who worked as a Team Lead from 01/01/2015 to 01/01/2016.",
        "Experience", "Freelance work for various clients", "Since early 2020",
        "Senior Software Engineer",  # a title alone, with no company, is not an entry
        "Education", "Studied design through online courses",
    ])  # fmt: skip
    assert _values(f) == {"candidateName": "Kavya Menon"}
    # Years without months are not precise enough to be dates.
    f = _extract(["Experience", "Northwind Analytics Pvt Ltd, Software Engineer, 2019 - 2023"])
    assert f["startDate"]["value"] is None and f["endDate"]["value"] is None
    assert f["employerName"]["value"] == "Northwind Analytics Pvt Ltd"


def test_a_job_title_is_never_taken_as_the_employer() -> None:
    f = _extract(["Work Experience", "Senior Software Engineer", "Jan 2021 - Dec 2023"])
    assert f["employerName"]["value"] is None and f["designation"]["value"] is None


def test_other_document_types_keep_their_existing_rules() -> None:
    letter = [
        "Example Systems Pvt Ltd", "Experience", "Employee Name: Synthetic Candidate",
        "Designation: Software Engineer", "Date of Joining: 01-07-2019",
    ]  # fmt: skip
    f = _extract(letter, document_class="EXPERIENCE_LETTER")
    assert f["employerName"]["value"] == "Example Systems Pvt Ltd"
    assert f["designation"]["confidence"] == 0.95 and f["startDate"]["value"] == "01-07-2019"
