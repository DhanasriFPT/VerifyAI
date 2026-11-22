"""AI explanation safety, deterministic wording and the reviewed-outcome rules."""

from __future__ import annotations

from typing import Any

import pytest

from verifyai.ai.base import AIError, AIRequest, AITask
from verifyai.ai.gateway import AIGateway
from verifyai.ai.language_policy import find_violations
from verifyai.ai.mock import MockAIProvider
from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.discrepancies.explanations import (
    INSTRUCTIONS,
    REQUIRED_SENTENCE,
    ExplainItem,
    check_explanation,
    explain,
    item_from_evidence,
    register_mock_handlers,
    template_explanation,
)
from verifyai.modules.discrepancies.review_domain import (
    FOLLOW_UP,
    REPORT_DISCLAIMER,
    ResolutionType,
    ReviewedItem,
    ReviewState,
    review_state,
    reviewed_outcome,
)
from verifyai.modules.discrepancies.rules import DiscrepancyCode, Impact

D, R = "CANDIDATE_DECLARED", ResolutionType

SPEC_EXAMPLE = [
    ExplainItem("DESIGNATION_MISMATCH", "designation", (D, "EXPERIENCE_LETTER")),
    ExplainItem("EMPLOYMENT_START_DATE_MISMATCH", "startDate", (D, "EXPERIENCE_LETTER")),
    ExplainItem("EMPLOYMENT_END_DATE_MISMATCH", "endDate", (D, "EXPERIENCE_LETTER")),
    ExplainItem("UAN_PERIOD_MISMATCH", "startDate", (D, "UAN_EPFO_EVIDENCE")),
    ExplainItem("UAN_PERIOD_MISMATCH", "endDate", (D, "UAN_EPFO_EVIDENCE")),
]
SPEC_TEXT = (
    "The candidate-declared designation and employment period differ from the information "
    "extracted from the submitted experience letter and UAN/EPFO evidence. Human review is "
    "required."
)


def gateway(handler: Any = None) -> AIGateway:
    provider = MockAIProvider()
    if handler is None:
        register_mock_handlers(provider)
    else:
        provider.register(AITask.EXPLAIN_DISCREPANCY, handler)
    return AIGateway(provider)


# --- wording --------------------------------------------------------------------------------------


def test_specification_example_wording() -> None:
    assert template_explanation(SPEC_EXAMPLE) == SPEC_TEXT
    e = explain(gateway(), SPEC_EXAMPLE, "SECTION")
    assert (e.text, e.source, e.provider, e.fallback_reason) == (SPEC_TEXT, "AI", "mock", None)
    assert e.prompt_version == "disc-explain-v1" and len(e.input_sha256) == 64


@pytest.mark.parametrize("code", list(DiscrepancyCode))
def test_every_code_has_neutral_wording(code: DiscrepancyCode) -> None:
    item = ExplainItem(code.value, "designation", (D, "EXPERIENCE_LETTER", "REQUIREMENT:PAYSLIP"))
    text = template_explanation([item])
    assert text.endswith(REQUIRED_SENTENCE)
    assert check_explanation(text) is None, text
    assert not find_violations(text)


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        ([ExplainItem("NAME_MISMATCH", "fullName", (D, "RESUME"))],
         "The candidate-declared name differs from the information extracted from the submitted "
         "resume. Human review is required."),
        ([ExplainItem("CROSS_DOCUMENT_MISMATCH", "employeeId", ("EXPERIENCE_LETTER", "PAYSLIP"))],
         "The employee ID differs between the submitted experience letter and payslip. Human "
         "review is required."),
        ([ExplainItem("MISSING_DOCUMENT", "PAYSLIP", ("REQUIREMENT:PAYSLIP",))],
         "A required payslip was not provided, so this part of the review is incomplete. Human "
         "review is required."),
        ([ExplainItem("EMPLOYMENT_GAP", None, (D,))],
         "There is a gap between two declared employments. A gap is not a discrepancy by itself "
         "and may have an ordinary explanation. Human review is required."),
        ([ExplainItem("DEGREE_MISMATCH", "degree", (D, "DEGREE_CERTIFICATE")),
          ExplainItem("MISSING_FIELD", "graduationYear", ("DEGREE_CERTIFICATE",))],
         "The candidate-declared degree differs from the information extracted from the submitted "
         "degree certificate. The graduation year could not be found in the submitted degree "
         "certificate, so this comparison is incomplete. Human review is required."),
    ],
)  # fmt: skip
def test_wording_examples(items: list[ExplainItem], expected: str) -> None:
    assert template_explanation(items) == expected


def test_item_from_evidence_keeps_only_source_types() -> None:
    evidence = [
        {"source": "CANDIDATE_DECLARED", "value": "Senior QA Engineer", "label": "Candidate"},
        {"source": "DOCUMENT", "document_type": "EXPERIENCE_LETTER", "value": "QA Engineer",
         "evidence_text": "Designation: QA Engineer"},
        {"source": "DOCUMENT", "document_type": "EXPERIENCE_LETTER", "value": "QA Engineer"},
    ]  # fmt: skip
    item = item_from_evidence("DESIGNATION_MISMATCH", "designation", evidence)
    assert item.sources == (D, "EXPERIENCE_LETTER")
    assert "QA Engineer" not in str(item.as_input())


def test_ai_request_carries_no_candidate_values_or_document_text() -> None:
    seen: list[AIRequest] = []

    def handler(r: AIRequest) -> dict[str, Any]:
        seen.append(r)
        return {"explanation": "The candidate-declared designation differs. Human review is "
                               "required."}  # fmt: skip

    evidence = [{"source": "CANDIDATE_DECLARED", "value": "Senior QA Engineer"},
                {"source": "DOCUMENT", "document_type": "EXPERIENCE_LETTER",
                 "value": "QA Engineer", "evidence_text": "Designation: QA Engineer"}]  # fmt: skip
    explain(gateway(handler), [item_from_evidence("DESIGNATION_MISMATCH", "designation", evidence)],
            "DISCREPANCY")  # fmt: skip
    [req] = seen
    assert req.untrusted_content is None
    assert "QA Engineer" not in str(req.structured_input)
    assert "do not add, remove or reassess" in INSTRUCTIONS


# --- refused output -------------------------------------------------------------------------------

FORBIDDEN_STATEMENTS = [
    "Candidate lied.",
    "Candidate committed fraud.",
    "Candidate provided fake documents.",
    "Candidate failed BGV.",
    "Candidate should be rejected.",
]


@pytest.mark.parametrize("sentence", FORBIDDEN_STATEMENTS)
def test_forbidden_statements_are_refused_and_replaced(sentence: str) -> None:
    text = f"{sentence} Human review is required."
    assert check_explanation(text) is not None
    e = explain(gateway(lambda _r: {"explanation": text}), SPEC_EXAMPLE, "SECTION")
    assert e.source == "TEMPLATE" and e.text == SPEC_TEXT
    assert e.fallback_reason in ("language_policy", "judgemental_wording")


@pytest.mark.parametrize(
    ("output", "reason"),
    [
        ({"explanation": "The designation differs from the experience letter, which suggests "
                         "deliberate misrepresentation. Human review is required."},
         "judgemental_wording"),
        ({"explanation": "The candidate-declared designation differs from the experience letter."},
         "missing_human_review_statement"),
        ({"explanation": "The documents appear authentic. Human review is required."},
         "language_policy"),
        ({"explanation": "The candidate is a high-risk hire. Human review is required."},
         "language_policy"),
        ({"text": "wrong schema"}, "ai_unavailable_or_invalid"),
        ({"explanation": "too short"}, "ai_unavailable_or_invalid"),
        ({"explanation": "x" * 601}, "ai_unavailable_or_invalid"),
    ],
)  # fmt: skip
def test_unsafe_or_invalid_ai_output_falls_back(output: dict[str, Any], reason: str) -> None:
    e = explain(gateway(lambda _r: output), SPEC_EXAMPLE, "SECTION")
    assert (e.source, e.fallback_reason, e.text) == ("TEMPLATE", reason, SPEC_TEXT)


def test_provider_failure_falls_back() -> None:
    def broken(_r: AIRequest) -> dict[str, Any]:
        raise AIError("provider down")

    e = explain(gateway(broken), SPEC_EXAMPLE, "SECTION")
    assert (e.source, e.fallback_reason, e.provider) == (
        "TEMPLATE",
        "ai_unavailable_or_invalid",
        "verifyai",
    )


def test_unregistered_task_falls_back() -> None:
    e = explain(AIGateway(MockAIProvider()), SPEC_EXAMPLE, "SECTION")
    assert e.source == "TEMPLATE"


def test_acceptable_ai_wording_is_kept() -> None:
    text = ("The declared designation and dates differ from the experience letter and the "
            "UAN/EPFO evidence. Human review is required.")  # fmt: skip
    e = explain(gateway(lambda _r: {"explanation": text}), SPEC_EXAMPLE, "SECTION")
    assert (e.source, e.text) == ("AI", text)


# --- human review rules ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("resolution", "state"),
    [(None, ReviewState.OPEN), (R.ACCEPTABLE_EXPLANATION, ReviewState.RESOLVED),
     (R.CANDIDATE_DATA_CORRECTED, ReviewState.RESOLVED),
     (R.AI_EXTRACTION_CORRECTED, ReviewState.RESOLVED),
     (R.ADDITIONAL_EVIDENCE_RECEIVED, ReviewState.RESOLVED),
     (R.NO_MATERIAL_DIFFERENCE, ReviewState.RESOLVED),
     (R.INSUFFICIENT_EVIDENCE, ReviewState.FOLLOW_UP),
     (R.REQUIRES_AUTHORITATIVE_VERIFICATION, ReviewState.FOLLOW_UP)],
)  # fmt: skip
def test_review_state(resolution: ResolutionType | None, state: ReviewState) -> None:
    assert review_state(resolution) == state


def test_resolution_types_match_specification() -> None:
    assert {r.value for r in ResolutionType} == {
        "CANDIDATE_DATA_CORRECTED", "AI_EXTRACTION_CORRECTED", "ADDITIONAL_EVIDENCE_RECEIVED",
        "ACCEPTABLE_EXPLANATION", "NO_MATERIAL_DIFFERENCE", "INSUFFICIENT_EVIDENCE",
        "REQUIRES_AUTHORITATIVE_VERIFICATION",
    }  # fmt: skip
    assert {R.INSUFFICIENT_EVIDENCE, R.REQUIRES_AUTHORITATIVE_VERIFICATION} == FOLLOW_UP


RR, INC = Impact.REVIEW_REQUIRED, Impact.INCOMPLETE
OUT = PreliminaryOutcome


@pytest.mark.parametrize(
    ("items", "outcome"),
    [
        ([], OUT.NO_MISMATCH_DETECTED),
        ([ReviewedItem(RR, None)], OUT.REVIEW_REQUIRED),
        ([ReviewedItem(INC, None)], OUT.INCOMPLETE),
        ([ReviewedItem(RR, R.ACCEPTABLE_EXPLANATION)], OUT.NO_MISMATCH_DETECTED),
        ([ReviewedItem(INC, R.ADDITIONAL_EVIDENCE_RECEIVED)], OUT.NO_MISMATCH_DETECTED),
        ([ReviewedItem(RR, R.REQUIRES_AUTHORITATIVE_VERIFICATION)], OUT.REVIEW_REQUIRED),
        ([ReviewedItem(RR, R.INSUFFICIENT_EVIDENCE)], OUT.INCOMPLETE),
        ([ReviewedItem(INC, R.REQUIRES_AUTHORITATIVE_VERIFICATION)], OUT.REVIEW_REQUIRED),
        ([ReviewedItem(RR, R.NO_MATERIAL_DIFFERENCE),
          ReviewedItem(RR, R.REQUIRES_AUTHORITATIVE_VERIFICATION),
          ReviewedItem(RR, R.INSUFFICIENT_EVIDENCE)], OUT.INCOMPLETE),
    ],
)  # fmt: skip
def test_reviewed_outcome(items: list[ReviewedItem], outcome: PreliminaryOutcome) -> None:
    assert reviewed_outcome(items) == outcome


def test_report_disclaimer_text() -> None:
    assert REPORT_DISCLAIMER == (
        "This report is based on candidate-provided information and submitted supporting "
        "evidence. It is an AI-assisted preliminary review and is not authoritative background "
        "verification."
    )
    assert not find_violations(REPORT_DISCLAIMER)
