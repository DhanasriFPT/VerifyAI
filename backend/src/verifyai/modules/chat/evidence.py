"""The evidence behind an answer about one case, limited to what the actor may already see.

* Analyst and auditor (``discrepancies:read``): the latest comparison and report.
* HR (``reports:read`` only): the latest *approved* report, nothing else.
* Candidate: the clarification requests sent to them, nothing else.

Identifiers are masked. Analyst notes are never included. Document text is data: it is shown as a
quoted value and never followed.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.ai.language_policy import find_violations
from verifyai.core.masking import mask_identifiers
from verifyai.modules.assistant.retrieval import Kind, build_chunks
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.cases.domain import PreliminaryOutcome
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.chat.facts import OUTCOME_LABELS
from verifyai.modules.chat.intents import ChatIntent
from verifyai.modules.chat.policy import ChatActor
from verifyai.modules.chat.schemas import Citation, Discrepancy, Fact, SuggestedAction
from verifyai.modules.discrepancies import review as rv
from verifyai.modules.discrepancies.models import ComparisonRun
from verifyai.modules.discrepancies.review_domain import ResolutionType, ReviewState, review_state
from verifyai.modules.discrepancies.review_models import PreliminaryReport, ReportApproval
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission

MAX_DISCREPANCIES = 12
MAX_FACTS = 20
NOT_PERMITTED = "Your role does not include this information."


@dataclass(frozen=True)
class Item:
    """One evidence line a model may explain and must cite."""

    id: str
    label: str
    text: str
    source: Citation


@dataclass
class Bundle:
    intro: str
    facts: list[Fact] = field(default_factory=list)
    discrepancies: list[Discrepancy] = field(default_factory=list)
    actions: list[SuggestedAction] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def cite(self, source: Citation) -> Citation:
        if source not in self.citations:
            self.citations.append(source)
        return source

    def fact(self, text: str, source: Citation) -> None:
        """Records wording outside the language policy is left out, not reworded."""
        text = text[:500]
        if find_violations(text):
            self.leave_out()
            return
        self.cite(source)
        self.facts.append(
            Fact(text=text, source_id=source.source_id, source_type=source.source_type)
        )

    def leave_out(self) -> None:
        text = "Some entries are not shown here. Open the case to see them."
        if text not in self.warnings:
            self.warnings.append(text)


class NotPermittedError(Exception):
    pass


def clean(value: Any) -> str:
    """One line, identifiers masked."""
    return mask_identifiers(" ".join(str(value).split()))[:300] if value is not None else ""


# --- which part of the case is asked about ------------------------------------------------------

_AREAS: tuple[tuple[str, frozenset[str]], ...] = (
    (r"employ|employer|\bjob\b|designation|company", frozenset({"EMPLOYMENT"})),
    (r"educat|degree|university|college|institut", frozenset({"EDUCATION"})),
    (r"identity|\bname\b|birth", frozenset({"PROFILE"})),
)


def _areas(question: str) -> frozenset[str]:
    q = question.lower()
    found: frozenset[str] = frozenset()
    for pattern, subjects in _AREAS:
        if re.search(pattern, q):
            found |= subjects
    return found


# Manual checks per area. Always a recommendation for a person.
_STEPS: dict[str, tuple[str, str]] = {
    "EMPLOYMENT": (
        "Check the offer, joining, experience and relieving letters",
        "Employment information differs. The candidate can also be asked to clarify.",
    ),
    "EDUCATION": (
        "Check the degree certificate and the marksheets",
        "Education information differs. The candidate can also be asked to clarify.",
    ),
    "PROFILE": (
        "Check the identity document against the entered details",
        "Personal information differs between sources.",
    ),
    "DOCUMENT": (
        "Open the original document and check the values that were read",
        "A document is incomplete or was hard to read.",
    ),
    "CASE": (
        "Check which required document is missing",
        "Information is missing. The candidate can be asked for it.",
    ),
}


def review_steps(
    subjects: Iterable[str], case_id: str, *, can_review: bool
) -> list[SuggestedAction]:
    link = f"/cases/{case_id}" + ("?tab=discrepancies" if can_review else "")
    wanted = set(subjects)
    return [
        SuggestedAction(label=label, reason=reason, link=link)
        for subject, (label, reason) in _STEPS.items()
        if subject in wanted
    ]


# --- discrepancies ------------------------------------------------------------------------------


@dataclass(frozen=True)
class RawDifference:
    id: str
    title: str
    subject: str
    field: str | None
    finding: str
    open: bool
    # {source, label, value, document_id, page}
    evidence: list[dict[str, Any]]


def _values(evidence: list[dict[str, Any]], source: str) -> str:
    values = [clean(e.get("value")) for e in evidence if e.get("source") == source]
    return "; ".join(dict.fromkeys(v for v in values if v))


def add_differences(
    b: Bundle, rows: list[RawDifference], *, source_type: str, can_review: bool, case_id: str
) -> None:
    """Differences found by the comparison rules, with both values and where they come from."""
    shown: list[RawDifference] = []
    for r in sorted(rows, key=lambda x: not x.open):
        finding = clean(r.finding)
        state = "No final decision yet." if r.open else "A person has decided on this."
        entered = _values(r.evidence, "CANDIDATE_DECLARED") or "not given"
        found = _values(r.evidence, "DOCUMENT") or "not given"
        if any(find_violations(t) for t in (r.title, finding, entered, found)):
            b.leave_out()
            continue
        if len(shown) == MAX_DISCREPANCIES:
            b.warnings.append(f"Only the first {MAX_DISCREPANCIES} differences are shown.")
            break
        shown.append(r)
        source = b.cite(Citation(source_id=r.id, source_type=source_type, display_label=r.title))
        for e in r.evidence:
            if e.get("document_id"):
                page = f", page {e['page']}" if e.get("page") else ""
                label = f"{clean(e.get('label'))}{page}"[:200]
                b.cite(
                    Citation(
                        source_id=str(e["document_id"]), source_type="DOCUMENT",
                        display_label=label,
                    )
                )  # fmt: skip
        b.discrepancies.append(
            Discrepancy(
                field=r.title, entered_value=entered, evidence_value=found,
                explanation=f"{finding} {state}", source_id=source.source_id,
                source_type=source.source_type,
            )
        )  # fmt: skip
        b.items.append(
            Item(
                id=f"D-{len(b.items) + 1}", label=r.title, source=source,
                text=f"{r.title}. Entered: '{entered}'. Documents: '{found}'. {finding} {state}",
            )
        )  # fmt: skip
    b.actions += review_steps((r.subject for r in shown if r.open), case_id, can_review=can_review)


def run_differences(db: Session, run: ComparisonRun) -> list[RawDifference]:
    rows = rv.run_discrepancies(db, run.id)
    history = rv.resolutions_by_discrepancy(db, [d.id for d in rows])
    notes = rv.notes_by_discrepancy(db, [d.id for d in rows])
    out = []
    for d in rows:
        h = history.get(d.id, [])
        state = review_state(
            ResolutionType(h[0].resolution) if h else None,
            escalated=rv.is_escalated(notes.get(d.id, []), len(h)),
        )
        out.append(
            RawDifference(
                id=str(d.id), title=d.title, subject=d.subject_type, field=d.field_name,
                finding=d.explanation, open=state != ReviewState.RESOLVED, evidence=d.evidence,
            )
        )  # fmt: skip
    return out


def report_differences(content: dict[str, Any], report_id: str) -> list[RawDifference]:
    """From a stored report. Each difference is cited as part of that report."""
    refs = {e["ref"]: e for e in content["evidence_references"]}
    documents = {d["ref"]: d["document_id"] for d in content["documents_received"]}
    out = []
    for key, is_open in (("open_discrepancies", True), ("resolved_discrepancies", False)):
        for i in content[key]:
            evidence = [
                {**refs[r], "document_id": documents.get(refs[r].get("document_ref"))}
                for r in i["evidence_refs"]
                if r in refs
            ]
            out.append(
                RawDifference(
                    id=report_id, title=i["title"], subject=i["subject_type"], field=i["field"],
                    finding=i["finding"], open=is_open, evidence=evidence,
                )
            )  # fmt: skip
    return out


# --- builders, one per kind of question ---------------------------------------------------------


def _latest_report(
    db: Session, case_id: uuid.UUID, *, approved_only: bool
) -> tuple[PreliminaryReport, bool] | None:
    stmt = (
        select(PreliminaryReport, ReportApproval.id)
        .outerjoin(ReportApproval, ReportApproval.report_id == PreliminaryReport.id)
        .where(PreliminaryReport.case_id == case_id)
        .order_by(PreliminaryReport.version_no.desc())
        .limit(1)
    )
    if approved_only:
        stmt = stmt.where(ReportApproval.id.is_not(None))
    row = db.execute(stmt).first()
    return (row[0], row[1] is not None) if row else None


def _reviewer(actor: ChatActor) -> bool:
    return Permission.DISCREPANCIES_READ in actor.case_permissions


def _report_summary(db: Session, actor: ChatActor, case: BgvCase, _q: str) -> Bundle | None:
    if Permission.REPORTS_READ not in actor.case_permissions:
        raise NotPermittedError
    found = _latest_report(db, case.id, approved_only=not _reviewer(actor))
    if found is None:
        return None
    report, approved = found
    c = report.content
    source = Citation(
        source_id=str(report.id), source_type="REPORT",
        display_label=f"Preliminary report, version {report.version_no}",
    )  # fmt: skip
    b = Bundle(f"Preliminary report for case {case.case_reference}:")
    state = "approved by a person" if approved else "a draft that nobody has approved yet"
    b.fact(f"Version {report.version_no} is {state}.", source)
    b.fact(f"Preliminary outcome: {OUTCOME_LABELS[PreliminaryOutcome(report.outcome)]}.", source)
    n = c["counts"]
    b.fact(
        f"Differences: {n['discrepancies']} in total, {n['open']} without a decision, "
        f"{n['follow_up']} to follow up, {n['resolved']} decided.",
        source,
    )
    b.fact(f"Documents received: {len(c['documents_received'])}.", source)
    if c["missing_information"]:
        b.fact(f"Entries with missing information: {len(c['missing_information'])}.", source)
    if c.get("automatic_review"):
        b.warnings.append("Some document values were not checked by a person.")
    open_rows = [r for r in report_differences(c, str(report.id)) if r.open]
    _add_report_rows(b, open_rows, source, case, can_review=_reviewer(actor))
    return b


def _add_report_rows(
    b: Bundle, rows: list[RawDifference], source: Citation, case: BgvCase, *, can_review: bool
) -> None:
    add_differences(
        b, rows, source_type="REPORT", can_review=can_review, case_id=str(case.id)
    )  # fmt: skip
    # All of them come from one report: cite it once, under its own name.
    b.citations = [x for x in b.citations if x.source_type != "REPORT"]
    b.citations.insert(0, source)
    b.items = [Item(id=i.id, label=i.label, text=i.text, source=source) for i in b.items]


def _stored_explanations(db: Session, run: ComparisonRun, b: Bundle) -> None:
    per_difference, _sections = rv.latest_explanations(db, run.id)
    for e in list(per_difference.values())[:MAX_FACTS]:
        source = Citation(
            source_id=str(e.id), source_type="EXPLANATION",
            display_label=f"Stored explanation, {e.prompt_version}",
        )  # fmt: skip
        maker = "an AI model" if e.source == "AI" else "a template"
        b.fact(f"{clean(e.text)} (Written by {maker}: {e.provider} {e.model_id}.)", source)


def _differences(db: Session, actor: ChatActor, case: BgvCase, question: str) -> Bundle | None:
    if actor.is_candidate:
        return _clarifications(db, actor, case, question)
    b = Bundle(f"Differences found by the comparison rules for case {case.case_reference}:")
    if _reviewer(actor):
        run = rv.latest_run(db, case.id)
        if run is None:
            return None
        if re.search(r"\bexplanations\b|explanation history", question.lower()):
            b.intro = f"Stored explanations for case {case.case_reference}:"
            _stored_explanations(db, run, b)
            return b if b.facts else None
        rows = run_differences(db, run)
        source = Citation(
            source_id=str(run.id), source_type="COMPARISON",
            display_label=f"Comparison {run.run_no}",
        )  # fmt: skip
    elif Permission.REPORTS_READ in actor.case_permissions:
        found = _latest_report(db, case.id, approved_only=True)
        if found is None:
            return None
        report, _approved = found
        rows = report_differences(report.content, str(report.id))
        source = Citation(
            source_id=str(report.id), source_type="REPORT",
            display_label=f"Preliminary report, version {report.version_no}",
        )  # fmt: skip
    else:
        raise NotPermittedError
    areas = _areas(question)
    if areas:
        rows = [r for r in rows if r.subject in areas]
    if re.search(r"unresolved|\bopen\b|undecided", question.lower()):
        rows = [r for r in rows if r.open]
    if not rows:
        b.fact("No differences of this kind are recorded.", source)
    elif _reviewer(actor):
        add_differences(
            b, rows, source_type="DISCREPANCY", can_review=True, case_id=str(case.id)
        )  # fmt: skip
    else:
        _add_report_rows(b, rows, source, case, can_review=False)
    return b


def _evidence(db: Session, actor: ChatActor, case: BgvCase, question: str) -> Bundle | None:
    if not (_reviewer(actor) and Permission.DOCUMENTS_READ in actor.case_permissions):
        raise NotPermittedError
    q = question.lower()
    chunks = [c for c in build_chunks(db, case) if c.kind == Kind.FIELD and c.document_id]
    named = [c for c in chunks if c.label.split(" · ")[0].lower() in q]
    b = Bundle(f"Values read from the documents of case {case.case_reference}:")
    for c in (named or chunks)[:MAX_FACTS]:
        source = Citation(
            source_id=str(c.document_id), source_type="DOCUMENT",
            display_label=c.label.split(" · ")[0][:200],
        )  # fmt: skip
        before = len(b.facts)
        b.fact(c.text, source)
        if len(b.facts) > before:
            b.items.append(
                Item(id=f"F-{len(b.items) + 1}", label=c.label, text=c.text, source=source)
            )
    if len(named or chunks) > MAX_FACTS:
        b.warnings.append(f"Only the first {MAX_FACTS} values are shown.")
    return b if b.facts else None


_ROW_RESULT = {
    "NO_MISMATCH_DETECTED": "no mismatch detected",
    "REVIEW_REQUIRED": "requires manual review",
    "INCOMPLETE": "incomplete",
}


def _comparison(db: Session, actor: ChatActor, case: BgvCase, question: str) -> Bundle | None:
    if not (_reviewer(actor) and Permission.DOCUMENTS_READ in actor.case_permissions):
        raise NotPermittedError
    run = rv.latest_run(db, case.id)
    if run is None:
        return None
    source = Citation(
        source_id=str(run.id), source_type="COMPARISON", display_label=f"Comparison {run.run_no}"
    )
    areas = _areas(question)
    lines: list[tuple[bool, str]] = []
    for s in run.matrix:
        if areas and s["subject_type"] not in areas:
            continue
        names = {c["key"]: c["label"] for c in s["columns"]}
        for row in s["rows"]:
            result = _ROW_RESULT.get(row["result"])
            values = [
                f"{clean(names.get(c['column'], c['column']))} '{clean(c['value'])}'"
                for c in row["cells"]
                if c.get("value")
            ]
            if result and values:
                text = f"{clean(s['title'])}, {row['label']}: {'; '.join(values)}: {result}."
                lines.append((row["result"] == "NO_MISMATCH_DETECTED", text))
    b = Bundle(f"Entered and extracted information for case {case.case_reference}:")
    for _same, text in sorted(lines, key=lambda x: x[0])[:MAX_FACTS]:
        before = len(b.facts)
        b.fact(text, source)
        if len(b.facts) > before:
            b.items.append(
                Item(id=f"C-{len(b.items) + 1}", label="Comparison", text=text, source=source)
            )
    if len(lines) > MAX_FACTS:
        b.warnings.append(f"Only the first {MAX_FACTS} rows are shown.")
    subjects = {r.subject for r in run_differences(db, run) if r.open}
    b.actions = review_steps(
        subjects & areas if areas else subjects, str(case.id), can_review=True
    )  # fmt: skip
    return b if b.facts else None


def _clarifications(db: Session, actor: ChatActor, case: BgvCase, _q: str) -> Bundle | None:
    """Corrections asked of the candidate (the message they received; no internal data)."""
    if not actor.is_candidate and not _reviewer(actor):
        raise NotPermittedError
    b = Bundle("Corrections that were requested:")
    for r in rv.clarifications_out(db, case.id):
        day = r.created_at.astimezone(UTC).date().isoformat()
        source = Citation(
            source_id=str(r.id), source_type="CLARIFICATION",
            display_label=f"Clarification request, {day}",
        )  # fmt: skip
        answered = "answered" if r.status == "RESPONDED" else "not answered yet"
        b.fact(f"Requested on {day} ({answered}): {clean(r.message)}", source)
    if not b.facts and not b.warnings:
        source = Citation(
            source_id=str(case.id), source_type="CASE",
            display_label=f"Case {case.case_reference}",
        )  # fmt: skip
        b.fact("No correction has been requested.", source)
    elif actor.is_candidate and any("not answered yet" in f.text for f in b.facts):
        b.actions = [
            SuggestedAction(
                label="Answer the questions shown on this page",
                reason="You can also upload another document there.",
            )
        ]
    return b


def _audit_history(db: Session, actor: ChatActor, case: BgvCase, question: str) -> Bundle | None:
    if Permission.AUDIT_READ not in actor.case_permissions:
        raise NotPermittedError
    stmt = (
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.case_id == case.id)
        .order_by(AuditLog.seq.desc())
        .limit(MAX_FACTS)
    )
    if "status" in question.lower():
        stmt = stmt.where(AuditLog.action == "case.status_changed")
    b = Bundle(f"Latest audit entries for case {case.case_reference}:")
    for log, name in db.execute(stmt):
        who = name or {"CANDIDATE": "the candidate", "AI": "an AI agent"}.get(
            log.actor_type, "the system"
        )
        change = ""
        if log.action == "case.status_changed":
            change = f" from {log.details.get('from')} to {log.details.get('to')}"
        when = log.occurred_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        b.fact(
            f"{when}: {log.action}{change}, by {who} ({log.outcome}).",
            Citation(
                source_id=str(log.id), source_type="AUDIT",
                display_label=f"Audit entry {log.seq}",
            ),
        )  # fmt: skip
    return b if b.facts else None


_Builder = Callable[[Session, ChatActor, BgvCase, str], Bundle | None]
BUILDERS: dict[ChatIntent, _Builder] = {
    ChatIntent.PRELIMINARY_REPORT_SUMMARY: _report_summary,
    ChatIntent.DISCREPANCY_EXPLANATION: _differences,
    ChatIntent.EVIDENCE_SUMMARY: _evidence,
    ChatIntent.EVIDENCE_COMPARISON: _comparison,
    ChatIntent.REJECTED_DOCUMENT_REASON: _clarifications,
    ChatIntent.AUDIT_HISTORY: _audit_history,
}
# Built from the candidate's evidence: only while their consent is active.
NEEDS_CONSENT = frozenset(
    {
        ChatIntent.PRELIMINARY_REPORT_SUMMARY,
        ChatIntent.DISCREPANCY_EXPLANATION,
        ChatIntent.EVIDENCE_SUMMARY,
        ChatIntent.EVIDENCE_COMPARISON,
    }
)


def open_subjects(db: Session, case: BgvCase) -> set[str]:
    run = rv.latest_run(db, case.id)
    return {r.subject for r in run_differences(db, run) if r.open} if run else set()
