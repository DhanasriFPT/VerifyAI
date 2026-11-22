"""Case state machine, evidence catalogue and candidate input validation."""

from __future__ import annotations

from datetime import date
from itertools import pairwise

import pytest
from pydantic import ValidationError

from verifyai.core.masking import mask_text
from verifyai.modules.candidates.schemas import CandidateCreate
from verifyai.modules.cases.domain import (
    EVIDENCE_CATALOGUE,
    HUMAN_ONLY_TARGETS,
    TERMINAL,
    TRANSITIONS,
    CaseStatus,
    EvidenceType,
    InvalidTransitionError,
    check_transition,
)
from verifyai.modules.cases.management_schemas import CancelRequest, CaseCreate

S = CaseStatus

HAPPY_PATH = [
    S.DRAFT, S.INVITED, S.CONSENT_PENDING, S.INFORMATION_PENDING, S.DOCUMENTS_PENDING,
    S.AI_PROCESSING, S.EXTRACTION_REVIEW, S.PRELIMINARY_REVIEW, S.ANALYST_REVIEW,
    S.READY_FOR_AUTHORITATIVE_VERIFICATION, S.PRELIMINARY_REVIEW_COMPLETED,
]  # fmt: skip


def test_every_status_has_a_transition_entry() -> None:
    assert set(TRANSITIONS) == set(CaseStatus)
    assert all(t in CaseStatus for targets in TRANSITIONS.values() for t in targets)


def test_happy_path_is_allowed_for_a_person() -> None:
    for src, dst in pairwise(HAPPY_PATH):
        check_transition(src, dst, "USER")


def test_terminal_states() -> None:
    assert {S.PRELIMINARY_REVIEW_COMPLETED, S.CANCELLED} == TERMINAL
    for src in TERMINAL:
        for dst in CaseStatus:
            with pytest.raises(InvalidTransitionError):
                check_transition(src, dst, "USER")


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (S.DRAFT, S.READY_FOR_AUTHORITATIVE_VERIFICATION),  # cannot skip the review
        (S.DRAFT, S.AI_PROCESSING),
        (S.INVITED, S.DOCUMENTS_PENDING),
        (S.AI_PROCESSING, S.PRELIMINARY_REVIEW_COMPLETED),
        (S.PRELIMINARY_REVIEW, S.READY_FOR_AUTHORITATIVE_VERIFICATION),  # analyst review first
        (S.READY_FOR_AUTHORITATIVE_VERIFICATION, S.CANCELLED),
    ],
)
def test_disallowed_transitions(src: CaseStatus, dst: CaseStatus) -> None:
    with pytest.raises(InvalidTransitionError):
        check_transition(src, dst, "USER")


@pytest.mark.parametrize("actor", ["AI", "SYSTEM", "CANDIDATE"])
def test_consequential_statuses_are_human_only(actor: str) -> None:
    assert {
        S.READY_FOR_AUTHORITATIVE_VERIFICATION,
        S.PRELIMINARY_REVIEW_COMPLETED,
        S.CANCELLED,
    } == (HUMAN_ONLY_TARGETS)
    with pytest.raises(InvalidTransitionError, match="authorised person"):
        check_transition(S.ANALYST_REVIEW, S.READY_FOR_AUTHORITATIVE_VERIFICATION, actor)
    with pytest.raises(InvalidTransitionError):
        check_transition(S.DRAFT, S.CANCELLED, actor)
    check_transition(S.DOCUMENTS_PENDING, S.AI_PROCESSING, actor)  # non-consequential is fine


def test_every_non_terminal_status_can_be_cancelled_except_handover() -> None:
    cancellable = {s for s, t in TRANSITIONS.items() if S.CANCELLED in t}
    assert cancellable == set(CaseStatus) - TERMINAL - {S.READY_FOR_AUTHORITATIVE_VERIFICATION}


def test_evidence_catalogue_covers_every_type_with_neutral_labels() -> None:
    assert set(EVIDENCE_CATALOGUE) == set(EvidenceType)
    assert "not" not in EVIDENCE_CATALOGUE[EvidenceType.UAN_EPFO_EVIDENCE][1].lower()
    assert EVIDENCE_CATALOGUE[EvidenceType.UAN_EPFO_EVIDENCE][1].startswith("Candidate-provided")


def _candidate(**kw: object) -> CandidateCreate:
    base: dict[str, object] = {
        "full_name": "  Synthetic   Person ",
        "email": "Synthetic.Person@Example.com",
        "position": "QA Engineer",
    }
    return CandidateCreate.model_validate({**base, **kw})


def test_candidate_normalises_whitespace_and_blank_optionals() -> None:
    c = _candidate(department="  ", phone="")
    assert c.full_name == "Synthetic Person" and c.department is None and c.phone is None


@pytest.mark.parametrize("phone", ["+91 98765 43210", "9876543210", "+1-202-555-0147"])
def test_valid_phone_numbers(phone: str) -> None:
    assert _candidate(phone=phone).phone == phone


@pytest.mark.parametrize("phone", ["12345", "abc1234567", "+91 98765 43210 99999 9", "<script>"])
def test_invalid_phone_numbers(phone: str) -> None:
    with pytest.raises(ValidationError):
        _candidate(phone=phone)


@pytest.mark.parametrize(
    "bad",
    [
        {"full_name": "   "},
        {"position": ""},
        {"email": "x"},
        {"expected_joining_date": "1990-01-01"},
    ],
)
def test_candidate_rejects_bad_input(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _candidate(**bad)


def test_case_create_rejects_duplicate_or_empty_evidence() -> None:
    base = {"candidate_id": "00000000-0000-0000-0000-000000000001", "due_date": date.today()}
    with pytest.raises(ValidationError):
        CaseCreate.model_validate({**base, "required_evidence": []})
    with pytest.raises(ValidationError):
        CaseCreate.model_validate({**base, "required_evidence": ["PAYSLIP", "PAYSLIP"]})
    with pytest.raises(ValidationError):
        CaseCreate.model_validate({**base, "required_evidence": ["SELFIE"]})


def test_cancel_reason_required() -> None:
    with pytest.raises(ValidationError):
        CancelRequest(reason="   ok   ")
    assert CancelRequest(reason="  Position   withdrawn ").reason == "Position withdrawn"


def test_phone_numbers_are_masked_in_logs() -> None:
    assert mask_text("call +91 98765 43210 now") == "call XXXXXX3210 now"
    assert mask_text("ref BGV-2026-00001 on 2026-11-18") == "ref BGV-2026-00001 on 2026-11-18"
