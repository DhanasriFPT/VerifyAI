"""Document Agent: output format, warnings, unreadable files, neutral wording."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.unit.test_agent_framework import evidence
from verifyai.modules.agents.base import AgentContext, AgentResult, check_result
from verifyai.modules.agents.document import DocumentAgent
from verifyai.modules.agents.domain import AgentStatus, FindingLabel
from verifyai.modules.agents.readings import DocumentReading, FieldReading
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.intelligence.domain import FIELD_SPECS


def fr(name: str, value: str | None, normalized: str | None = None, conf: float = 0.9,
       flags: tuple[str, ...] = ()) -> FieldReading:  # fmt: skip
    return FieldReading(f"f-{name}", name, FIELD_SPECS[name].kind.value, value, normalized, conf,
                        1, flags)  # fmt: skip


def reading(t: E = E.EXPERIENCE_LETTER, *fields: FieldReading, **kw: Any) -> DocumentReading:
    base: dict[str, Any] = {
        "document_id": f"d-{t.value}", "version_id": "v", "submitted_as": t, "analysis_id": "a",
        "status": "COMPLETED", "quality": "READABLE", "detected_type": t.value,
        "detection_confidence": 0.92, "ocr_engine": "pypdf", "ocr_status": "OK",
        "ocr_confidence": 0.97, "page_count": 1, "model": "mock:mock-v1", "fields": fields,
    }  # fmt: skip
    return DocumentReading(**(base | kw))


def run(*readings: DocumentReading) -> AgentResult:
    ctx = AgentContext(uuid.uuid4(), evidence(), {}, readings)
    return check_result(DocumentAgent().run(ctx))  # check_result: wording and evidence rules


def only(result: AgentResult) -> dict[str, Any]:
    (d,) = result.output["documents"]
    return d  # type: ignore[no-any-return]


def codes(d: dict[str, Any]) -> set[str]:
    return {w["code"] for w in d["warnings"]}


def test_specified_json_for_an_experience_letter() -> None:
    r = run(
        reading(
            E.EXPERIENCE_LETTER,
            fr("candidateName", "Synthetic Candidate", "SYNTHETIC CANDIDATE"),
            fr("employerName", "ABC Technologies", "ABC TECHNOLOGIES"),
            fr("startDate", "01-03-2021", "2021-03-01", 0.88),
            fr("endDate", "31 December 2023", "2023-12-31"),
            fr("designation", "Software Engineer", "Software Engineer"),
        )
    )
    d = only(r)
    assert r.status is AgentStatus.COMPLETED and r.findings == () and r.model == "mock:mock-v1"
    assert d["document_type"] == "EXPERIENCE_LETTER"
    assert d["fields"] == {
        "employee_name": "Synthetic Candidate", "employer": "ABC Technologies",
        "start_date": "2021-03-01", "end_date": "2023-12-31",
        "designation": "Software Engineer",
    }  # fmt: skip
    assert d["confidence"]["start_date"] == 0.88 and d["warnings"] == []
    assert r.output["counts"] == {"documents": 1, "readable": 1, "warnings": 0}


def test_education_documents_name_a_candidate() -> None:
    d = only(
        run(
            reading(
                E.DEGREE_CERTIFICATE,
                fr("candidateName", "Synthetic Candidate"),
                fr("institution", "Example Institute"),
                fr("graduationYear", "Passed in 2019", "2019"),
            )
        )
    )
    assert d["fields"] == {"candidate_name": "Synthetic Candidate", "college": "Example Institute",
                           "graduation_year": "2019"}  # fmt: skip


@pytest.mark.parametrize("t", list(E))
def test_every_document_type_is_supported(t: E) -> None:
    d = only(run(reading(t)))
    assert d["document_type"] == t.value and d["readable"] is True


@pytest.mark.parametrize(
    "kw",
    [
        {"quality": "UNREADABLE", "detected_type": "UNKNOWN", "ocr_status": "NO_TEXT"},
        {"status": "FAILED", "quality": "UNREADABLE", "detected_type": "UNKNOWN"},
        {"analysis_id": None, "status": None, "quality": None, "detected_type": None},
    ],
)
def test_unreadable_document_is_reported_not_guessed(kw: dict[str, Any]) -> None:
    r = run(reading(E.MARKSHEET, **kw), reading(E.RESUME))
    bad = r.output["documents"][0]
    assert bad["readable"] is False and bad["fields"] == {} and bad["warnings"]
    assert bad["document_type"] == "MARKSHEET" and bad["type_identified"] is False
    (f,) = r.findings
    assert (f.check, f.label) == ("DOCUMENT_READABILITY", FindingLabel.INSUFFICIENT_INFORMATION)
    assert f.evidence[0].document_id == bad["document_id"]
    assert r.output["counts"]["readable"] == 1  # the other document is not affected


def test_different_document_type_names_both_sources() -> None:
    r = run(reading(E.DEGREE_CERTIFICATE, detected_type="PAYSLIP", detection_confidence=0.8))
    assert only(r)["document_type"] == "PAYSLIP"
    assert only(r)["submitted_as"] == "DEGREE_CERTIFICATE"
    (f,) = r.findings
    assert (f.check, f.label, f.confidence) == ("DOCUMENT_TYPE", FindingLabel.DISCREPANCY, 0.8)
    assert [e.value for e in f.evidence] == ["Degree certificate", "Payslip"]


def test_unidentified_type_is_a_warning_only() -> None:
    r = run(reading(detected_type="UNKNOWN", detection_confidence=0.0))
    assert "TYPE_UNKNOWN" in codes(only(r)) and r.findings == ()
    assert only(r)["document_type"] == "EXPERIENCE_LETTER"


def test_quality_and_value_warnings() -> None:
    d = only(
        run(
            reading(
                E.EXPERIENCE_LETTER,
                fr("designation", "Engineer", "Engineer", 0.3, ("low_source_text_confidence",)),
                fr("endDate", "sometime", None, 0.9, ("not_normalizable",)),
                fr("employerName", None, None, 0.0, ("ungrounded_value_discarded",)),
                fr("employeeId", None, None, 0.0),
                quality="LOW_QUALITY", status="COMPLETED_WITH_ERRORS",
                failed_stages=("classification",),
            )
        )
    )  # fmt: skip
    assert codes(d) == {"LOW_QUALITY", "PARTLY_READ", "LOW_CONFIDENCE", "UNCLEAR_TEXT",
                        "UNUSUAL_FORMAT", "VALUE_NOT_FOUND_IN_TEXT"}  # fmt: skip
    low = next(w for w in d["warnings"] if w["code"] == "LOW_CONFIDENCE")
    assert low["field"] == "designation"
    # A value that was not found stays empty and has no confidence.
    assert d["fields"]["employer"] is None and "employer" not in d["confidence"]


def test_missing_pages() -> None:
    r = run(reading(quality="INCOMPLETE"))
    assert "PAGES_MISSING" in codes(only(r))
    assert r.findings[0].label is FindingLabel.INSUFFICIENT_INFORMATION


def test_document_values_are_data_not_wording() -> None:
    # A value taken from a document may contain any words; it must not break the agent.
    d = only(run(reading(E.EXPERIENCE_LETTER, fr("employerName", "Verified Genuine Systems"))))
    assert d["fields"]["employer"] == "Verified Genuine Systems"
