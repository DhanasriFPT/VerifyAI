"""Case workflow vocabulary (from the approved specification).

Preliminary outcomes are deliberately limited to three neutral values. A case with no outcome
yet is "not started". Prohibited terminology is defined in ``verifyai.ai.language_policy``.
"""

from __future__ import annotations

from enum import StrEnum


class CaseStatus(StrEnum):
    DRAFT = "DRAFT"
    INVITED = "INVITED"
    CONSENT_PENDING = "CONSENT_PENDING"
    INFORMATION_PENDING = "INFORMATION_PENDING"
    DOCUMENTS_PENDING = "DOCUMENTS_PENDING"
    AI_PROCESSING = "AI_PROCESSING"
    EXTRACTION_REVIEW = "EXTRACTION_REVIEW"
    PRELIMINARY_REVIEW = "PRELIMINARY_REVIEW"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    ANALYST_REVIEW = "ANALYST_REVIEW"
    READY_FOR_AUTHORITATIVE_VERIFICATION = "READY_FOR_AUTHORITATIVE_VERIFICATION"
    PRELIMINARY_REVIEW_COMPLETED = "PRELIMINARY_REVIEW_COMPLETED"
    CANCELLED = "CANCELLED"


class PreliminaryOutcome(StrEnum):
    """Precedence: INCOMPLETE > REVIEW_REQUIRED > NO_MISMATCH_DETECTED."""

    INCOMPLETE = "INCOMPLETE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    NO_MISMATCH_DETECTED = "NO_MISMATCH_DETECTED"


# Dashboard metric definitions (single source of truth, also documented in the API schema).
AWAITING_CONSENT = frozenset({CaseStatus.INVITED, CaseStatus.CONSENT_PENDING})
AWAITING_DOCUMENTS = frozenset({CaseStatus.INFORMATION_PENDING, CaseStatus.DOCUMENTS_PENDING})
AI_PROCESSING = frozenset({CaseStatus.AI_PROCESSING})
EXTRACTION_REVIEW = frozenset({CaseStatus.EXTRACTION_REVIEW})
CLARIFICATION_PENDING = frozenset({CaseStatus.CLARIFICATION_REQUIRED})
READY_FOR_HUMAN_VERIFICATION = frozenset({CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION})
COMPLETED = frozenset({CaseStatus.PRELIMINARY_REVIEW_COMPLETED})
CLOSED = frozenset(
    {
        CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION,
        CaseStatus.PRELIMINARY_REVIEW_COMPLETED,
        CaseStatus.CANCELLED,
    }
)
# Statuses in which a BGV analyst is expected to act.
ANALYST_ACTIONABLE = frozenset(
    {CaseStatus.EXTRACTION_REVIEW, CaseStatus.PRELIMINARY_REVIEW, CaseStatus.ANALYST_REVIEW}
)
AWAITING_CANDIDATE = frozenset({CaseStatus.CLARIFICATION_REQUIRED})


# --- Case lifecycle -------------------------------------------------------------------------
# Allowed transitions (spec workflow). Status changes happen only through named actions in the
# service layer (invite, cancel, and later consent/upload/review actions) - there is no generic
# "set status" API.
_S = CaseStatus
TRANSITIONS: dict[CaseStatus, frozenset[CaseStatus]] = {
    _S.DRAFT: frozenset({_S.INVITED, _S.CANCELLED}),
    _S.INVITED: frozenset({_S.CONSENT_PENDING, _S.CANCELLED}),
    _S.CONSENT_PENDING: frozenset({_S.INFORMATION_PENDING, _S.CANCELLED}),
    _S.INFORMATION_PENDING: frozenset({_S.DOCUMENTS_PENDING, _S.CANCELLED}),
    _S.DOCUMENTS_PENDING: frozenset({_S.AI_PROCESSING, _S.CANCELLED}),
    _S.AI_PROCESSING: frozenset({_S.EXTRACTION_REVIEW, _S.DOCUMENTS_PENDING, _S.CANCELLED}),
    _S.EXTRACTION_REVIEW: frozenset({_S.PRELIMINARY_REVIEW, _S.DOCUMENTS_PENDING, _S.CANCELLED}),
    _S.PRELIMINARY_REVIEW: frozenset({_S.ANALYST_REVIEW, _S.CLARIFICATION_REQUIRED, _S.CANCELLED}),
    _S.CLARIFICATION_REQUIRED: frozenset({_S.ANALYST_REVIEW, _S.DOCUMENTS_PENDING, _S.CANCELLED}),
    _S.ANALYST_REVIEW: frozenset(
        {
            _S.CLARIFICATION_REQUIRED,
            _S.READY_FOR_AUTHORITATIVE_VERIFICATION,
            _S.PRELIMINARY_REVIEW_COMPLETED,
            _S.CANCELLED,
        }
    ),
    _S.READY_FOR_AUTHORITATIVE_VERIFICATION: frozenset({_S.PRELIMINARY_REVIEW_COMPLETED}),
    _S.PRELIMINARY_REVIEW_COMPLETED: frozenset(),
    _S.CANCELLED: frozenset(),
}

TERMINAL = frozenset(s for s, targets in TRANSITIONS.items() if not targets)

# Consequential statuses that only a human may set - never AI or automated system actors.
HUMAN_ONLY_TARGETS = frozenset(
    {
        _S.READY_FOR_AUTHORITATIVE_VERIFICATION,
        _S.PRELIMINARY_REVIEW_COMPLETED,
        _S.CANCELLED,
    }
)

HUMAN_ACTORS = frozenset({"USER"})


class InvalidTransitionError(Exception):
    def __init__(self, source: CaseStatus, target: CaseStatus, reason: str) -> None:
        super().__init__(f"Cannot move case from {source.value} to {target.value}: {reason}")
        self.source, self.target, self.reason = source, target, reason


def check_transition(source: CaseStatus, target: CaseStatus, actor_type: str) -> None:
    if target not in TRANSITIONS[source]:
        raise InvalidTransitionError(source, target, "transition not allowed")
    if target in HUMAN_ONLY_TARGETS and actor_type not in HUMAN_ACTORS:
        raise InvalidTransitionError(source, target, "only an authorised person may do this")


# --- Evidence catalogue ---------------------------------------------------------------------
class EvidenceArea(StrEnum):
    IDENTITY = "IDENTITY"
    EMPLOYMENT = "EMPLOYMENT"
    EDUCATION = "EDUCATION"
    UAN = "UAN"


class EvidenceType(StrEnum):
    IDENTITY_DOCUMENT = "IDENTITY_DOCUMENT"
    RESUME = "RESUME"
    OFFER_LETTER = "OFFER_LETTER"
    EXPERIENCE_LETTER = "EXPERIENCE_LETTER"
    RELIEVING_LETTER = "RELIEVING_LETTER"
    PAYSLIP = "PAYSLIP"
    DEGREE_CERTIFICATE = "DEGREE_CERTIFICATE"
    MARKSHEET = "MARKSHEET"
    UAN_EPFO_EVIDENCE = "UAN_EPFO_EVIDENCE"


EVIDENCE_CATALOGUE: dict[EvidenceType, tuple[EvidenceArea, str]] = {
    EvidenceType.IDENTITY_DOCUMENT: (EvidenceArea.IDENTITY, "Identity document"),
    EvidenceType.RESUME: (EvidenceArea.EMPLOYMENT, "Resume"),
    EvidenceType.OFFER_LETTER: (EvidenceArea.EMPLOYMENT, "Offer letter"),
    EvidenceType.EXPERIENCE_LETTER: (EvidenceArea.EMPLOYMENT, "Experience letter"),
    EvidenceType.RELIEVING_LETTER: (EvidenceArea.EMPLOYMENT, "Relieving letter"),
    EvidenceType.PAYSLIP: (EvidenceArea.EMPLOYMENT, "Payslip"),
    EvidenceType.DEGREE_CERTIFICATE: (EvidenceArea.EDUCATION, "Degree certificate"),
    EvidenceType.MARKSHEET: (EvidenceArea.EDUCATION, "Marksheet"),
    EvidenceType.UAN_EPFO_EVIDENCE: (EvidenceArea.UAN, "Candidate-provided UAN/EPFO evidence"),
}
