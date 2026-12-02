"""Human review vocabulary: resolution types, discrepancy review status and the reviewed outcome.

Only people resolve discrepancies. The outcome after human review is derived from the analyst's
decisions with the same precedence as the comparison (INCOMPLETE > REVIEW_REQUIRED >
NO_MISMATCH_DETECTED) and becomes the case outcome only when the analyst approves the report.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.discrepancies.rules import Impact


class ResolutionType(StrEnum):
    CANDIDATE_DATA_CORRECTED = "CANDIDATE_DATA_CORRECTED"
    AI_EXTRACTION_CORRECTED = "AI_EXTRACTION_CORRECTED"
    ADDITIONAL_EVIDENCE_RECEIVED = "ADDITIONAL_EVIDENCE_RECEIVED"
    ACCEPTABLE_EXPLANATION = "ACCEPTABLE_EXPLANATION"
    NO_MATERIAL_DIFFERENCE = "NO_MATERIAL_DIFFERENCE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    REQUIRES_AUTHORITATIVE_VERIFICATION = "REQUIRES_AUTHORITATIVE_VERIFICATION"


RESOLUTION_LABELS: dict[ResolutionType, str] = {
    ResolutionType.CANDIDATE_DATA_CORRECTED: "Candidate data corrected",
    ResolutionType.AI_EXTRACTION_CORRECTED: "AI extraction corrected",
    ResolutionType.ADDITIONAL_EVIDENCE_RECEIVED: "Additional evidence received",
    ResolutionType.ACCEPTABLE_EXPLANATION: "Acceptable explanation",
    ResolutionType.NO_MATERIAL_DIFFERENCE: "No material difference",
    ResolutionType.INSUFFICIENT_EVIDENCE: "Insufficient evidence",
    ResolutionType.REQUIRES_AUTHORITATIVE_VERIFICATION: "Requires authoritative verification",
}


class FindingDecision(StrEnum):
    """How the analyst's decision relates to the AI-assisted finding."""

    STANDS = "STANDS"  # the difference stands; it needs follow-up
    CLEARED = "CLEARED"  # the analyst cleared it; nothing remains for this finding


# Decisions that leave something for a person to follow up outside VerifyAI.
FOLLOW_UP = frozenset(
    {ResolutionType.INSUFFICIENT_EVIDENCE, ResolutionType.REQUIRES_AUTHORITATIVE_VERIFICATION}
)


def finding_decision(resolution: ResolutionType) -> FindingDecision:
    """Accept finding = the difference stands (follow-up); reject = the analyst cleared it."""
    return FindingDecision.STANDS if resolution in FOLLOW_UP else FindingDecision.CLEARED


class ReviewState(StrEnum):
    OPEN = "OPEN"  # no human decision yet
    RESOLVED = "RESOLVED"  # decided; nothing left to follow up
    FOLLOW_UP = "FOLLOW_UP"  # decided; needs follow-up (insufficient / authoritative check)
    ESCALATED = "ESCALATED"  # referred to an administrator; waits for their decision


def review_state(resolution: ResolutionType | None, *, escalated: bool = False) -> ReviewState:
    if escalated:
        return ReviewState.ESCALATED
    if resolution is None:
        return ReviewState.OPEN
    return ReviewState.FOLLOW_UP if resolution in FOLLOW_UP else ReviewState.RESOLVED


class NoteKind(StrEnum):
    """Analyst notes on a discrepancy that are not decisions."""

    COMMENT = "COMMENT"  # internal comment; never shown to the candidate
    ESCALATION = "ESCALATION"  # refer the finding to an administrator for the decision


NOTE_LABELS: dict[NoteKind, str] = {
    NoteKind.COMMENT: "Comment",
    NoteKind.ESCALATION: "Escalated",
}


@dataclass(frozen=True)
class ReviewedItem:
    impact: Impact
    resolution: ResolutionType | None


def reviewed_outcome(items: Iterable[ReviewedItem]) -> PreliminaryOutcome:
    """Outcome after human review.

    * no decision yet -> the item keeps its comparison impact
    * INSUFFICIENT_EVIDENCE -> INCOMPLETE
    * REQUIRES_AUTHORITATIVE_VERIFICATION -> REVIEW_REQUIRED
    * any other decision -> cleared by the analyst
    """
    impacts: set[str] = set()
    for i in items:
        if i.resolution is None:
            impacts.add(i.impact.value)
        elif i.resolution == ResolutionType.INSUFFICIENT_EVIDENCE:
            impacts.add(PreliminaryOutcome.INCOMPLETE.value)
        elif i.resolution == ResolutionType.REQUIRES_AUTHORITATIVE_VERIFICATION:
            impacts.add(PreliminaryOutcome.REVIEW_REQUIRED.value)
    if PreliminaryOutcome.INCOMPLETE.value in impacts:
        return PreliminaryOutcome.INCOMPLETE
    if PreliminaryOutcome.REVIEW_REQUIRED.value in impacts:
        return PreliminaryOutcome.REVIEW_REQUIRED
    return PreliminaryOutcome.NO_MISMATCH_DETECTED


class ReportStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"


REPORT_DISCLAIMER = (
    "This report is based on candidate-provided information and submitted supporting evidence. "
    "It is an AI-assisted preliminary review and is not authoritative background verification."
)

# Always listed in the report: VerifyAI never replaces the issuing organisations.
STANDARD_HUMAN_VERIFICATION = (
    "Confirm identity with the issuing authority through an authorised channel.",
    "Confirm each employment (employer, dates, designation) directly with the employer or an "
    "authorised background-verification provider.",
    "Confirm each qualification directly with the issuing institution or university.",
    "Confirm UAN/EPFO employment history only through authorised EPFO channels; VerifyAI only "
    "reviewed the candidate-provided evidence and never requests EPFO credentials or OTPs.",
)
