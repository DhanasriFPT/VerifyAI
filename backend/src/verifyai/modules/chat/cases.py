"""Finding cases from everyday words ("00206", a name) and answering questions about many cases.

Everything here is limited to the cases the person may ask about (``policy.case_filter``).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from verifyai.ai.language_policy import find_violations
from verifyai.modules.cases.domain import (
    ANALYST_ACTIONABLE,
    AWAITING_CONSENT,
    AWAITING_DOCUMENTS,
    CLOSED,
    CaseStatus,
    PreliminaryOutcome,
)
from verifyai.modules.cases.models import BgvCase, Candidate, VerificationRequirement
from verifyai.modules.chat import policy
from verifyai.modules.chat.facts import OUTCOME_LABELS, STATUS_LABELS, document_labels
from verifyai.modules.chat.intents import candidate_references, case_references
from verifyai.modules.chat.policy import ChatActor
from verifyai.modules.chat.safety import normalise
from verifyai.modules.chat.schemas import Citation, Confidence, Fact, Reply, SuggestedAction
from verifyai.modules.documents.models import CandidateDocument

MAX_ROWS = 8
MAX_LINKS = 5
S = CaseStatus

# --- which case is meant --------------------------------------------------------------------------

_NUMBER = re.compile(
    r"\b(?:case|id|number|no\.?)\s*(?:id|number|no\.?)?\s*[#:]?\s*(\d{1,6})\b|"
    r"\b(\d{1,6})\s+(?:case|candidate)\b|#(\d{1,6})\b|\b(0\d{2,6})\b"
)
# Ordinary words that could also be part of a (demo) name.
_NOT_NAMES = frozenset(
    "about action analyst approved audit candidate case cases changed check compare "  # noqa: SIM905
    "complete consent demo details discrepancies document documents evidence explain "
    "extracted extraction first from have history human information last letter list "
    "mark missing need next open pending please preliminary process processing "
    "progress report required review show status step summary synthetic tell test "
    "that there this verification what when where which with chat rose will grace ".split()
)


@dataclass
class Found:
    named: bool = False  # the question names something
    cases: list[BgvCase] = field(default_factory=list)


def _query(actor: ChatActor) -> Any:
    return (
        select(BgvCase)
        .join(Candidate, Candidate.id == BgvCase.candidate_id)
        .where(*policy.case_filter(actor))
        .order_by(BgvCase.created_at.desc(), BgvCase.id)
        .limit(20)
    )


def find(
    db: Session, actor: ChatActor, question: str, current: BgvCase | None, *, names: bool
) -> Found:
    refs, codes = case_references(question), candidate_references(question)
    if refs or codes:
        # Candidates name their own case at most; for others everything is filtered by access.
        stmt = _query(actor)
        rows = db.execute(
            stmt.where(or_(BgvCase.case_reference.in_(refs), Candidate.candidate_code.in_(codes)))
        ).scalars()
        return Found(True, list(rows))
    if actor.is_candidate:
        return Found()
    q = normalise(question)
    numbers = {int(next(g for g in m.groups() if g)) for m in _NUMBER.finditer(q)}
    if numbers:
        wanted = [f"{n:05d}" for n in sorted(numbers)]
        rows = db.execute(
            _query(actor).where(
                or_(
                    Candidate.candidate_code.in_([f"CAND-{w}" for w in wanted]),
                    *(BgvCase.case_reference.like(f"BGV-%-{w}") for w in wanted),
                )
            )
        ).scalars()
        return Found(True, list(rows))
    return _by_name(db, actor, q, current) if names else Found()


def _by_name(db: Session, actor: ChatActor, q: str, current: BgvCase | None) -> Found:
    name = func.lower(Candidate.full_name)
    full = list(
        db.execute(_query(actor).where(func.strpos(f" {q} ", func.concat(" ", name)) > 0)).scalars()
    )
    if full:
        return Found(True, full)
    if current is not None:
        return Found()  # a single common word must not move the talk to somebody else
    words = [w for w in re.findall(r"[a-z]{4,}", q) if w not in _NOT_NAMES]
    if not words:
        return Found()
    parts = cast(func.string_to_array(name, " "), ARRAY(Text))
    some = list(db.execute(_query(actor).where(parts.overlap(words))).scalars())
    return Found(bool(some), some)


# --- questions about many cases -------------------------------------------------------------------

_STATUS_WORDS: tuple[tuple[str, frozenset[CaseStatus]], ...] = (
    (r"\bai\b|process", frozenset({S.AI_PROCESSING})),
    (r"consent", AWAITING_CONSENT),
    (r"document|information", AWAITING_DOCUMENTS),
    (r"extraction", frozenset({S.EXTRACTION_REVIEW})),
    (r"clarif", frozenset({S.CLARIFICATION_REQUIRED})),
    (r"analyst review", frozenset({S.ANALYST_REVIEW})),
    (r"preliminary review(?! complete)", frozenset({S.PRELIMINARY_REVIEW})),
    (r"ready|human verification", frozenset({S.READY_FOR_AUTHORITATIVE_VERIFICATION})),
    (r"complete|done|finished", frozenset({S.PRELIMINARY_REVIEW_COMPLETED})),
    (r"cancel", frozenset({S.CANCELLED})),
    (r"draft", frozenset({S.DRAFT})),
    (r"invited|invitation", frozenset({S.INVITED})),
    (r"review", frozenset(ANALYST_ACTIONABLE)),
)
_OUTCOME_WORDS: tuple[tuple[str, PreliminaryOutcome], ...] = (
    (r"\bincomplete\b", PreliminaryOutcome.INCOMPLETE),
    (r"review required|requires? review|need(s|ing)? review", PreliminaryOutcome.REVIEW_REQUIRED),
    (r"no mismatch", PreliminaryOutcome.NO_MISMATCH_DETECTED),
    (r"mismatch|discrepan|differ", PreliminaryOutcome.REVIEW_REQUIRED),
)


_MISSING = re.compile(
    r"\bmissing\b|\boutstanding documents?\b|\bnot (been )?(provided|uploaded|received|submitted)"
)


def _mine_or_late(actor: ChatActor, q: str) -> tuple[list[Any], list[str]]:
    conditions: list[Any] = []
    words: list[str] = []
    if re.search(r"\bmy\b|\bmine\b|assigned to me", q):
        conditions.append(
            or_(
                BgvCase.assigned_hr_id == actor.user_id,
                BgvCase.assigned_analyst_id == actor.user_id,
            )
        )
        words.append("assigned to you")
    if re.search(r"overdue|\blate\b|past due", q):
        conditions += [
            BgvCase.due_date < date.today(),
            BgvCase.status.not_in([s.value for s in CLOSED]),
        ]
        words.append("overdue")
    return conditions, words


def _filters(actor: ChatActor, question: str) -> tuple[list[Any], list[str]]:
    """(conditions, the same in words)."""
    q = normalise(question)
    conditions, words = _mine_or_late(actor, q)
    for pattern, outcome in _OUTCOME_WORDS:
        if re.search(pattern, q):
            conditions.append(BgvCase.preliminary_outcome == outcome.value)
            words.append(f'outcome "{OUTCOME_LABELS[outcome]}"')
            return conditions, words
    for pattern, statuses in _STATUS_WORDS:
        if re.search(pattern, q):
            conditions.append(BgvCase.status.in_([s.value for s in statuses]))
            words.append(" or ".join(STATUS_LABELS[s] for s in CaseStatus if s in statuses))
            return conditions, words
    if re.search(r"open|pending|active|running|current|ongoing", q):
        conditions.append(BgvCase.status.not_in([s.value for s in CLOSED]))
        words.append("still open")
    return conditions, words


def _rows_reply(
    db: Session, text: str, rows: list[BgvCase], notes: dict[uuid.UUID, str] | None = None
) -> Reply:
    names: dict[Any, str] = {}
    if rows:
        found = db.execute(
            select(Candidate.id, Candidate.full_name).where(
                Candidate.id.in_({r.candidate_id for r in rows})
            )
        )
        names = {r.id: r.full_name for r in found}
    facts: list[Fact] = []
    cites: list[Citation] = []
    actions: list[SuggestedAction] = []
    for c in rows:
        line = (
            f"{c.case_reference}, {names.get(c.candidate_id, '')}: "
            f"{STATUS_LABELS[CaseStatus(c.status)]}"
        )
        if c.preliminary_outcome:
            line += f", {OUTCOME_LABELS[PreliminaryOutcome(c.preliminary_outcome)]}"
        note = (notes or {}).get(c.id)
        if note:
            line += f". {note}"
        if find_violations(line):
            line = f"{c.case_reference}: {STATUS_LABELS[CaseStatus(c.status)]}"
            if note:
                line += f". {note}"
        facts.append(Fact(text=f"{line}."[:500], source_id=str(c.id), source_type="CASE"))
        cites.append(
            Citation(
                source_id=str(c.id), source_type="CASE", display_label=f"Case {c.case_reference}"
            )
        )
        if len(actions) < MAX_LINKS:
            actions.append(
                SuggestedAction(
                    label=f"Open {c.case_reference}", reason="See the details.",
                    link=f"/cases/{c.id}",
                )
            )  # fmt: skip
    return Reply(
        answer=text, facts=facts, citations=cites, suggested_actions=actions,
        confidence=Confidence.SUPPORTED,
    )  # fmt: skip


def choose(db: Session, text: str, rows: list[BgvCase]) -> Reply:
    return _rows_reply(db, text, rows[:MAX_ROWS])


def recent(db: Session, actor: ChatActor) -> list[BgvCase]:
    """Open cases, the latest change first."""
    return list(
        db.execute(
            select(BgvCase)
            .where(
                *policy.case_filter(actor), BgvCase.status.not_in([s.value for s in CLOSED])
            )
            .order_by(BgvCase.status_changed_at.desc(), BgvCase.id)
            .limit(MAX_LINKS)
        ).scalars()
    )  # fmt: skip


def missing_documents(db: Session, actor: ChatActor, question: str) -> Reply:
    """Open cases where a required document has not been received, checked file by file."""
    conditions, words = _mine_or_late(actor, normalise(question))
    open_cases = [
        *policy.case_filter(actor),
        BgvCase.status.not_in([s.value for s in CLOSED]),
        *conditions,
    ]
    received = (
        select(CandidateDocument.id)
        .where(
            CandidateDocument.case_id == BgvCase.id,
            CandidateDocument.document_type == VerificationRequirement.document_type,
            CandidateDocument.removed_at.is_(None),
        )
        .exists()
    )
    missing: dict[uuid.UUID, set[str]] = {}
    for case_id, kind in db.execute(
        select(BgvCase.id, VerificationRequirement.document_type)
        .join(VerificationRequirement, VerificationRequirement.case_id == BgvCase.id)
        .where(*open_cases, VerificationRequirement.is_required, ~received)
    ):
        missing.setdefault(case_id, set()).add(kind)
    total = db.execute(select(func.count()).select_from(BgvCase).where(*open_cases)).scalar() or 0
    which = f" ({', '.join(words)})" if words else ""
    noun = "open case" if total == 1 else "open cases"
    if not missing:
        return _rows_reply(
            db, f"No required documents are missing. I checked {total} {noun}{which}.", []
        )
    rows = list(
        db.execute(
            select(BgvCase)
            .where(BgvCase.id.in_(missing))
            .order_by(BgvCase.status_changed_at.desc(), BgvCase.id)
            .limit(MAX_ROWS)
        ).scalars()
    )
    verb = "has" if len(missing) == 1 else "have"
    text = f"{len(missing)} of {total} {noun}{which} {verb} missing required documents."
    if len(missing) > len(rows):
        text += f"\nThe {len(rows)} that changed last:"
    notes = {c.id: "Not received: " + ", ".join(document_labels(missing[c.id])) for c in rows}
    return _rows_reply(db, text, rows, notes)


def listing(db: Session, actor: ChatActor, question: str) -> Reply:
    if _MISSING.search(normalise(question)):
        return missing_documents(db, actor, question)
    access = policy.case_filter(actor)
    conditions, words = _filters(actor, question)
    by_status = {
        CaseStatus(r.status): r.n
        for r in db.execute(
            select(BgvCase.status, func.count().label("n"))
            .where(*access, *conditions)
            .group_by(BgvCase.status)
        )
    }
    total = sum(by_status.values())
    which = f" ({', '.join(words)})" if words else ""
    if total == 0:
        everything = db.execute(select(func.count()).select_from(BgvCase).where(*access)).scalar()
        return _rows_reply(
            db, f"No, there are no such cases{which}. You can ask about {everything} in total.", []
        )
    rows = list(
        db.execute(
            select(BgvCase)
            .where(*access, *conditions)
            .order_by(BgvCase.status_changed_at.desc(), BgvCase.id)
            .limit(MAX_ROWS)
        ).scalars()
    )
    noun = "case" if total == 1 else "cases"
    text = f"{total} {noun}{which}."
    if len(by_status) > 1:
        stages = [f"{STATUS_LABELS[s]}: {by_status[s]}" for s in CaseStatus if s in by_status]
        text += "\n" + "\n".join(stages)
    if total > len(rows):
        text += f"\nThe {len(rows)} that changed last:"
    return _rows_reply(db, text, rows)
