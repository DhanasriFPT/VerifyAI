"""Answers read straight from the database. They work even when no AI model is available.

Candidates get simple stages: never internal review stages, outcomes, staff names or notes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.modules.cases.domain import (
    EVIDENCE_CATALOGUE,
    TERMINAL,
    CaseStatus,
    EvidenceType,
    PreliminaryOutcome,
)
from verifyai.modules.cases.models import BgvCase, VerificationRequirement
from verifyai.modules.chat.intents import ChatIntent
from verifyai.modules.chat.policy import ChatActor
from verifyai.modules.chat.schemas import Citation, Confidence, Fact, Reply, SuggestedAction
from verifyai.modules.documents.models import CandidateDocument
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission

S = CaseStatus
STATUS_LABELS: dict[CaseStatus, str] = {
    S.DRAFT: "Draft",
    S.INVITED: "Invited",
    S.CONSENT_PENDING: "Awaiting consent",
    S.INFORMATION_PENDING: "Awaiting information",
    S.DOCUMENTS_PENDING: "Awaiting documents",
    S.AI_PROCESSING: "AI processing",
    S.EXTRACTION_REVIEW: "Extraction review",
    S.PRELIMINARY_REVIEW: "Preliminary review",
    S.CLARIFICATION_REQUIRED: "Clarification required",
    S.ANALYST_REVIEW: "Analyst review",
    S.READY_FOR_AUTHORITATIVE_VERIFICATION: "Ready for human verification",
    S.PRELIMINARY_REVIEW_COMPLETED: "Preliminary review completed",
    S.CANCELLED: "Cancelled",
}
OUTCOME_LABELS: dict[PreliminaryOutcome, str] = {
    PreliminaryOutcome.INCOMPLETE: "Incomplete",
    PreliminaryOutcome.REVIEW_REQUIRED: "Review required",
    PreliminaryOutcome.NO_MISMATCH_DETECTED: "No mismatch detected",
}
# What the candidate sees, and what they can do. Internal review stages look the same to them.
_CANDIDATE: dict[CaseStatus, tuple[str, str]] = {
    S.INVITED: ("Waiting for your consent", "Read the consent notice and decide."),
    S.CONSENT_PENDING: ("Waiting for your consent", "Read the consent notice and decide."),
    S.INFORMATION_PENDING: ("Waiting for your information", "Fill in your details."),
    S.DOCUMENTS_PENDING: ("Waiting for your documents", "Upload your documents, then submit."),
    S.CLARIFICATION_REQUIRED: (
        "Waiting for your clarification",
        "Answer the questions shown on this page.",
    ),
    S.CANCELLED: ("Closed", "Contact the organization that invited you."),
}
_CANDIDATE_SUBMITTED = ("Submitted and under review", "Nothing is needed from you now.")

# Staff next step per status: (action, reason, workspace tab). Always a recommendation.
_STAFF_NEXT: dict[CaseStatus, tuple[str, str, str]] = {
    S.DRAFT: ("Invite the candidate", "The case has not been sent yet.", "details"),
    S.INVITED: ("Wait for the candidate", "They have not started yet.", "details"),
    S.CONSENT_PENDING: ("Wait for consent", "The candidate has not given consent.", "details"),
    S.INFORMATION_PENDING: (
        "Wait for the candidate's details", "Their information is not complete.", "details",
    ),
    S.DOCUMENTS_PENDING: (
        "Follow up on documents", "The candidate has not submitted yet.", "documents",
    ),
    S.AI_PROCESSING: ("Wait for processing", "The documents are being read.", "documents"),
    S.EXTRACTION_REVIEW: (
        "Check the extracted values", "A person needs to check what was read.", "documents",
    ),
    S.PRELIMINARY_REVIEW: (
        "Review the findings", "An analyst needs to look at the comparison.", "discrepancies",
    ),
    S.CLARIFICATION_REQUIRED: (
        "Wait for the candidate's answer", "A clarification was requested.", "human-review",
    ),
    S.ANALYST_REVIEW: (
        "Finish the analyst review", "Open items need a human decision.", "human-review",
    ),
    S.READY_FOR_AUTHORITATIVE_VERIFICATION: (
        "Arrange human verification", "The preliminary review is ready for it.", "report",
    ),
}  # fmt: skip


@dataclass(frozen=True)
class CaseFacts:
    """The few fields needed to answer. Nothing else about the case leaves this module."""

    case_id: str
    reference: str
    status: CaseStatus
    consent_withdrawn: bool
    outcome: PreliminaryOutcome | None
    due: str | None
    submitted: str | None
    analyst: str | None
    required: tuple[str, ...]
    missing: tuple[str, ...]


def document_labels(types: Iterable[str]) -> tuple[str, ...]:
    wanted = set(types)
    return tuple(EVIDENCE_CATALOGUE[t][1] for t in EvidenceType if t.value in wanted)


def load(db: Session, case: BgvCase, *, consent_withdrawn: bool) -> CaseFacts:
    required = set(
        db.execute(
            select(VerificationRequirement.document_type).where(
                VerificationRequirement.case_id == case.id, VerificationRequirement.is_required
            )
        ).scalars()
    )
    received = set(
        db.execute(
            select(CandidateDocument.document_type).where(
                CandidateDocument.case_id == case.id, CandidateDocument.removed_at.is_(None)
            )
        ).scalars()
    )
    analyst = None
    if case.assigned_analyst_id:
        analyst = db.execute(
            select(User.full_name).where(User.id == case.assigned_analyst_id)
        ).scalar()
    return CaseFacts(
        case_id=str(case.id),
        reference=case.case_reference,
        status=CaseStatus(case.status),
        consent_withdrawn=consent_withdrawn,
        outcome=PreliminaryOutcome(case.preliminary_outcome) if case.preliminary_outcome else None,
        due=case.due_date.isoformat() if case.due_date else None,
        submitted=case.submitted_at.date().isoformat() if case.submitted_at else None,
        analyst=analyst,
        required=document_labels(required),
        missing=document_labels(required - received),
    )


def _candidate_stage(f: CaseFacts) -> tuple[str, str]:
    if f.consent_withdrawn and f.status != S.CANCELLED:
        return (
            "You have withdrawn your consent",
            "Contact the organization that invited you, or give consent again if it is offered.",
        )
    return _CANDIDATE.get(f.status, _CANDIDATE_SUBMITTED)


def _status(f: CaseFacts, actor: ChatActor) -> str:
    return _candidate_stage(f)[0] if actor.is_candidate else STATUS_LABELS[f.status]


def _next(f: CaseFacts, actor: ChatActor) -> list[SuggestedAction]:
    if actor.is_candidate:
        stage, step = _candidate_stage(f)
        return [SuggestedAction(label=step, reason=f"{stage}.")]
    if f.status in TERMINAL:
        return []
    label, reason, tab = _STAFF_NEXT[f.status]
    # HR is not sent to tabs it cannot open.
    if tab in ("discrepancies", "human-review") and (
        Permission.DISCREPANCIES_READ not in actor.case_permissions
    ):
        tab = ""
    link = f"/cases/{f.case_id}" + (f"?tab={tab}" if tab else "")
    return [SuggestedAction(label=label, reason=reason, link=link)]


def answer(intent: ChatIntent, f: CaseFacts, actor: ChatActor) -> Reply:
    case = Citation(source_id=f.case_id, source_type="CASE", display_label=f"Case {f.reference}")
    docs = Citation(
        source_id=f.case_id, source_type="REQUIREMENTS",
        display_label=f"Required documents, {f.reference}",
    )  # fmt: skip

    def fact(text: str, source: Citation) -> Fact:
        return Fact(text=text, source_id=source.source_id, source_type=source.source_type)

    status = fact(f"Current status: {_status(f, actor)}.", case)
    missing = [fact(f"Not received: {m}.", docs) for m in f.missing]
    total, received = len(f.required), len(f.required) - len(f.missing)
    if total:
        share = round(100 * received / total)
        count = fact(f"{received} of {total} required documents received ({share}%).", docs)
    else:
        count = fact("No documents are required for this case yet.", docs)

    facts = [status]
    cites = [case]
    actions: list[SuggestedAction] = []
    if intent == ChatIntent.MISSING_DOCUMENTS:
        facts, cites = [count, *missing], [docs]
        if not total:
            text = f"No documents are required for case {f.reference} yet."
        elif missing:
            verb = "documents are" if len(missing) > 1 else "document is"
            text = f"{len(missing)} required {verb} missing for case {f.reference}."
        else:
            text = f"All required documents for case {f.reference} have been received."
    elif intent == ChatIntent.CASE_PROGRESS:
        facts, cites = [status, count], [case, docs]
        text = f"Progress of case {f.reference}:"
    elif intent == ChatIntent.NEXT_ACTION:
        actions = _next(f, actor)
        if missing and f.status == S.DOCUMENTS_PENDING:
            facts, cites = [status, *missing], [case, docs]
        text = (
            "Suggested next step, for you to confirm:"
            if actions
            else f"Case {f.reference} is closed. There is no next step."
        )
    else:
        text = f"Status of case {f.reference}:"
        facts.append(count)
        cites.append(docs)
        actions = _next(f, actor)
        if f.submitted:
            facts.append(fact(f"Submitted by the candidate on {f.submitted}.", case))
        if not actor.is_candidate:
            if f.consent_withdrawn:
                facts.append(fact("The candidate has withdrawn their consent.", case))
            outcome = OUTCOME_LABELS[f.outcome] if f.outcome else "not available yet"
            facts.append(fact(f"Preliminary outcome: {outcome}.", case))
            facts.append(fact(f"Assigned analyst: {f.analyst or 'nobody yet'}.", case))
            if f.due:
                facts.append(fact(f"Due date: {f.due}.", case))
    return Reply(
        answer=text, facts=facts, suggested_actions=actions, citations=cites,
        confidence=Confidence.SUPPORTED,
    )  # fmt: skip
