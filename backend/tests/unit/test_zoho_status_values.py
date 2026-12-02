"""Milestone 10: the status values sent to Zoho People (pure functions; no database)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations import status_sync as ss
from verifyai.modules.integrations.zoho import can_update

FIELDS = {"bgv_case_id": "A", "bgv_status": "B", "review_status": "C", "completed_date": "D"}


@pytest.mark.parametrize(
    ("scopes", "ok"),
    [
        ("ZOHOPEOPLE.forms.READ", False),
        ("ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE", True),
        ("ZOHOPEOPLE.forms.READ ZOHOPEOPLE.forms.ALL", True),
        ("ZOHOPEOPLE.forms.UPDATEX", False),
        (None, False),
    ],
)
def test_update_scope_is_required(scopes: str | None, ok: bool) -> None:
    assert can_update(scopes) is ok


def test_every_preliminary_outcome_has_one_zoho_label() -> None:
    assert set(ss._OUTCOME_STATUS) == set(PreliminaryOutcome)
    assert len(set(ss._OUTCOME_STATUS.values())) == len(PreliminaryOutcome)
    # The six labels from the specification, and nothing that reads as an official result.
    assert {s.value for s in ss.BgvStatus} == {
        "PENDING", "IN_PROGRESS", "CLEAR_PRELIMINARY", "REVIEW_REQUIRED", "DISCREPANCY_FOUND",
        "INSUFFICIENT_INFORMATION",
    }  # fmt: skip
    words = " ".join([*ss.BgvStatus, *ss.ReviewStatus, ss.RESULT_TYPE]).upper()
    for forbidden in ("VERIFIED", "PASSED", "FAILED", "FAKE", "FRAUD", "GENUINE"):
        assert forbidden not in words


def test_values_are_plain_status_text_with_the_configured_date_format() -> None:
    approved = datetime(2026, 12, 1, 23, 30, tzinfo=UTC)
    v = ss.StatusValues(
        "BGV-2026-00001", ss.BgvStatus.CLEAR_PRELIMINARY, ss.ReviewStatus.COMPLETED, approved
    )
    assert ss.value_strings(v, "dd-MMM-yyyy") == {
        "bgv_case_id": "BGV-2026-00001", "bgv_status": "CLEAR_PRELIMINARY",
        "review_status": "COMPLETED", "completed_date": "01-Dec-2026",
        "result_type": "AI-Assisted Preliminary BGV Result",
    }  # fmt: skip
    pending = ss.StatusValues("BGV-2026-00002", ss.BgvStatus.PENDING, ss.ReviewStatus.NOT_STARTED,
                              None)  # fmt: skip
    assert ss.value_strings(pending, "yyyy-MM-dd")["completed_date"] == ""


def test_status_mapping_validation() -> None:
    assert ss.validate_status_mapping({**FIELDS, "result_type": " "}, "yyyy-MM-dd") == FIELDS
    with pytest.raises(m.MappingError, match="Completed date"):
        ss.validate_status_mapping({k: v for k, v in FIELDS.items() if k != "completed_date"},
                                   "yyyy-MM-dd")  # fmt: skip
    with pytest.raises(m.MappingError, match="own Zoho field"):
        ss.validate_status_mapping({**FIELDS, "review_status": "B"}, "yyyy-MM-dd")
    with pytest.raises(m.MappingError, match="Unknown"):
        ss.validate_status_mapping({**FIELDS, "documents": "E"}, "yyyy-MM-dd")
    with pytest.raises(m.MappingError, match="date format"):
        ss.validate_status_mapping(FIELDS, "%d")


def test_digest_changes_only_with_what_is_sent() -> None:
    values = {"bgv_case_id": "BGV-1", "bgv_status": "PENDING"}
    fields = {"bgv_case_id": "A", "bgv_status": "B"}
    base = ss._digest("employee", "ZP-1", values, fields)
    assert base == ss._digest("employee", "ZP-1", dict(reversed(values.items())), fields)
    assert base != ss._digest("employee", "ZP-1", {**values, "bgv_status": "IN_PROGRESS"}, fields)
    assert base != ss._digest("employee", "ZP-1", values, {**fields, "bgv_status": "Other"})
    assert base != ss._digest("employee", "ZP-2", values, fields)
