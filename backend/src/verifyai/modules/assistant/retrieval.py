"""Case-scoped retrieval for the assistant (RAG over one case's authorised evidence).

Every query here is filtered by the single case id the caller was authorised for (and by RLS on
the organisation). Nothing outside that case can be retrieved, whatever the question says.

Evidence is turned into small, citable chunks (documents, extracted fields, discrepancies with
their evidence, human decisions, clarifications, verification requirements). Values are shown as
reviewed by people and identifiers are masked. Retrieval is deterministic: intent routing for the
supported question types, then lexical scoring as a fallback.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.masking import mask_identifiers
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.cases.models import BgvCase, VerificationRequirement
from verifyai.modules.discrepancies import review as rv
from verifyai.modules.discrepancies.review_domain import (
    RESOLUTION_LABELS,
    STANDARD_HUMAN_VERIFICATION,
    ResolutionType,
    ReviewState,
    review_state,
)
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.intelligence.domain import FIELD_SPECS, ReviewStatus
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField

LOW_CONFIDENCE = 0.75
MAX_CHUNKS = 20


class Kind(StrEnum):
    DOCUMENT = "DOCUMENT"
    REQUIREMENT = "REQUIREMENT"
    FIELD = "FIELD"
    DISCREPANCY = "DISCREPANCY"
    EVIDENCE = "EVIDENCE"
    CLARIFICATION = "CLARIFICATION"
    VERIFICATION = "VERIFICATION"


class Intent(StrEnum):
    MISSING = "MISSING"
    WHY_REVIEW = "WHY_REVIEW"
    DATE_MISMATCH = "DATE_MISMATCH"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    EXTRACTED = "EXTRACTED"
    HUMAN_VERIFICATION = "HUMAN_VERIFICATION"
    EVIDENCE = "EVIDENCE"
    GENERAL = "GENERAL"


@dataclass(frozen=True)
class Chunk:
    id: str  # short citation id, unique within one answer, e.g. "FIELD-3"
    kind: Kind
    label: str
    text: str
    document_id: str | None = None
    field_id: str | None = None
    discrepancy_id: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)

    def tokens(self) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", f"{self.label} {self.text}".lower()))


def _clean(value: Any) -> str:
    """One line, identifiers masked (chunks are serialised one per line for the model)."""
    return mask_identifiers(" ".join(str(value).split())) if value is not None else ""


def _doc_label(t: str) -> str:
    try:
        return EVIDENCE_CATALOGUE[EvidenceType(t)][1]
    except ValueError:
        return t


_REVIEW_WORDS = {
    ReviewStatus.APPROVED.value: "approved by analyst",
    ReviewStatus.EDITED.value: "corrected by analyst",
    ReviewStatus.AUTO_ACCEPTED.value: "accepted automatically, not checked by a person",
    ReviewStatus.AUTO_EXCLUDED.value: "could not be read clearly",
    ReviewStatus.PENDING.value: "awaiting analyst review",
    ReviewStatus.EXTRACTION_REJECTED.value: "marked not usable by analyst",
    ReviewStatus.UNAVAILABLE.value: "marked not in the document by analyst",
}


class _Ids:
    def __init__(self) -> None:
        self.n: dict[Kind, int] = {}

    def next(self, kind: Kind) -> str:
        self.n[kind] = self.n.get(kind, 0) + 1
        return f"{kind.value}-{self.n[kind]}"


def build_chunks(db: Session, case: BgvCase) -> list[Chunk]:
    """All citable evidence of one case (the caller has already been authorised for it)."""
    ids = _Ids()
    chunks: list[Chunk] = []
    docs = list(
        db.execute(
            select(CandidateDocument)
            .where(CandidateDocument.case_id == case.id, CandidateDocument.removed_at.is_(None))
            .order_by(CandidateDocument.created_at, CandidateDocument.id)
        ).scalars()
    )
    present: dict[str, int] = {}
    for doc in docs:
        version = db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        if version is None:
            continue
        present[doc.document_type] = present.get(doc.document_type, 0) + 1
        label = _doc_label(doc.document_type)
        analysis = db.execute(
            select(DocumentAnalysis)
            .where(DocumentAnalysis.version_id == version.id)
            .order_by(DocumentAnalysis.run_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        quality = analysis.quality.replace("_", " ").lower() if analysis else "not analysed"
        filename = _clean(version.original_filename)
        chunks.append(
            Chunk(
                ids.next(Kind.DOCUMENT), Kind.DOCUMENT, f"{label}: {filename}",
                f"{label} '{filename}' (version {version.version_no}) was "
                f"received; automated reading quality: {quality}.",
                document_id=str(doc.id), attrs={"document_type": doc.document_type},
            )
        )  # fmt: skip
        if analysis is None:
            continue
        for f in db.execute(
            select(ExtractedField)
            .where(ExtractedField.analysis_id == analysis.id)
            .order_by(ExtractedField.field_name)
        ).scalars():
            spec = FIELD_SPECS.get(f.field_name)
            flabel = spec.label if spec else f.field_name
            status = f.review_status
            if status == ReviewStatus.EDITED.value:
                value = f.reviewed_value
            elif status in (
                ReviewStatus.APPROVED.value,
                ReviewStatus.AUTO_ACCEPTED.value,
                ReviewStatus.PENDING.value,
            ):
                value = f.value
            else:
                value = None
            shown = f"'{_clean(value)}'" if value else "no usable value"
            where = f"; page {f.page}" if f.page else ""
            src = f"; source text: '{_clean(f.evidence_text)}'" if f.evidence_text and value else ""
            chunks.append(
                Chunk(
                    ids.next(Kind.FIELD), Kind.FIELD, f"{label} · {flabel}",
                    f"{label} · {flabel}: {shown} ({_REVIEW_WORDS.get(status, status)}; "
                    f"extraction confidence {round(f.confidence * 100)}%{where}{src}).",
                    document_id=str(doc.id), field_id=str(f.id),
                    attrs={"document_type": doc.document_type, "field_name": f.field_name,
                           "confidence": f.confidence, "has_value": value is not None},
                )
            )  # fmt: skip

    for t in db.execute(
        select(VerificationRequirement.document_type).where(
            VerificationRequirement.case_id == case.id, VerificationRequirement.is_required
        )
    ).scalars():
        n = present.get(t, 0)
        label = _doc_label(t)
        chunks.append(
            Chunk(
                ids.next(Kind.REQUIREMENT), Kind.REQUIREMENT, f"Required evidence: {label}",
                f"Required evidence '{label}': "
                + (f"provided ({n} document{'s' if n != 1 else ''})." if n else "not provided."),
                attrs={"document_type": t, "provided": bool(n)},
            )
        )  # fmt: skip

    run = rv.latest_run(db, case.id)
    if run is not None:
        sections = {s["key"]: s["title"] for s in run.matrix}
        items = rv.run_discrepancies(db, run.id)
        history = rv.resolutions_by_discrepancy(db, [d.id for d in items])
        for d in items:
            h = history.get(d.id)
            res = ResolutionType(h[0].resolution) if h else None
            state = review_state(res)
            decision = (
                f"Analyst decision: {RESOLUTION_LABELS[res]} ('{_clean(h[0].note)}')."
                if h and res else "No analyst decision yet."
            )  # fmt: skip
            key = rv.section_key_for(d)
            area = sections.get(key or "", "Case")
            impact = "incomplete" if d.impact == "INCOMPLETE" else "review required"
            did = ids.next(Kind.DISCREPANCY)
            chunks.append(
                Chunk(
                    did, Kind.DISCREPANCY, f"{d.title} ({area})",
                    f"{d.title} ({area}; {impact}): {_clean(d.explanation)} {decision}",
                    discrepancy_id=str(d.id),
                    attrs={"code": d.code, "subject_type": d.subject_type, "area": area,
                           "state": state.value, "resolution": res.value if res else None},
                )
            )  # fmt: skip
            for e in d.evidence:
                page = f", page {e['page']}" if e.get("page") else ""
                src = (
                    f", source text '{_clean(e['evidence_text'])}'"
                    if e.get("evidence_text")
                    else ""
                )
                value = f": '{_clean(e['value'])}'" if e.get("value") else ""
                chunks.append(
                    Chunk(
                        ids.next(Kind.EVIDENCE), Kind.EVIDENCE, f"Evidence for {d.title}",
                        f"Evidence for '{d.title}' — {_clean(e.get('label'))}{value}{page}{src}.",
                        document_id=e.get("document_id"), field_id=e.get("field_id"),
                        discrepancy_id=str(d.id), attrs={"code": d.code, "parent": did},
                    )
                )  # fmt: skip
            if state != ReviewState.RESOLVED:
                chunks.append(
                    Chunk(
                        ids.next(Kind.VERIFICATION), Kind.VERIFICATION,
                        f"Follow-up: {d.title}",
                        f"'{d.title}' ({area}) still needs human follow-up: "
                        + (RESOLUTION_LABELS[res] if res else "no analyst decision yet") + ".",
                        discrepancy_id=str(d.id), attrs={"code": d.code},
                    )
                )  # fmt: skip

    for i, text in enumerate(STANDARD_HUMAN_VERIFICATION, start=1):
        chunks.append(
            Chunk(ids.next(Kind.VERIFICATION), Kind.VERIFICATION,
                  f"Human-verification requirement {i}", text, attrs={"standard": True})
        )  # fmt: skip

    for c in rv.clarifications_out(db, case.id):
        reply = (
            f" Candidate response (candidate-provided text): '{_clean(c.response_text)}'."
            if c.response_text
            else " No response yet."
        )
        chunks.append(
            Chunk(
                ids.next(Kind.CLARIFICATION), Kind.CLARIFICATION, "Clarification request",
                f"Clarification asked of the candidate: '{_clean(c.message)}'.{reply}",
                attrs={"attachments": len(c.attachments)},
            )
        )  # fmt: skip
    return chunks


# --- intent routing -------------------------------------------------------------------------------

_DOC_WORDS: tuple[tuple[str, str], ...] = (
    (r"experience (letter|certificate)", "EXPERIENCE_LETTER"),
    (r"relieving", "RELIEVING_LETTER"),
    (r"pay ?slip|salary slip", "PAYSLIP"),
    (r"\buan\b|epfo|provident", "UAN_EPFO_EVIDENCE"),
    (r"degree|convocation", "DEGREE_CERTIFICATE"),
    (r"mark ?sheet|grade card", "MARKSHEET"),
    (r"identity|\bid\b|pan card|passport|aadhaar", "IDENTITY_DOCUMENT"),
    (r"resume|\bcv\b|curriculum", "RESUME"),
    (r"offer letter", "OFFER_LETTER"),
)
_AREAS: tuple[tuple[str, frozenset[str], frozenset[str]], ...] = (
    # (pattern, subject types, codes)
    (r"employ|employer|\bjob\b|work|designation|company", frozenset({"EMPLOYMENT"}), frozenset()),
    (r"educat|degree|university|college|institut|graduat", frozenset({"EDUCATION"}), frozenset()),
    (r"identity|\bname\b|birth|\bdob\b", frozenset({"PROFILE"}), frozenset()),
    (r"\buan\b|epfo", frozenset(), frozenset({"UAN_EMPLOYER_MISMATCH", "UAN_PERIOD_MISMATCH"})),
)
DATE_CODES = frozenset({
    "EMPLOYMENT_START_DATE_MISMATCH", "EMPLOYMENT_END_DATE_MISMATCH", "UAN_PERIOD_MISMATCH",
    "EMPLOYMENT_GAP", "EMPLOYMENT_OVERLAP",
})  # fmt: skip
MISSING_CODES = frozenset({"MISSING_DOCUMENT", "MISSING_FIELD"})
_TOPIC_CODES: tuple[tuple[str, frozenset[str]], ...] = (
    (r"designation|title|role", frozenset({"DESIGNATION_MISMATCH"})),
    (r"start|joining|\bend\b|leaving|date|period", DATE_CODES),
    (r"employer|company", frozenset({"EMPLOYER_NAME_MISMATCH", "UAN_EMPLOYER_MISMATCH"})),
    (r"employee id", frozenset({"EMPLOYEE_ID_MISMATCH"})),
    (r"\bname\b", frozenset({"NAME_MISMATCH", "NAME_VARIATION"})),
    (r"degree", frozenset({"DEGREE_MISMATCH"})),
    (r"institut|university|college", frozenset({"INSTITUTION_MISMATCH"})),
    (r"speciali[sz]ation|branch", frozenset({"SPECIALIZATION_MISMATCH"})),
    (r"graduation|year of passing", frozenset({"GRADUATION_YEAR_MISMATCH"})),
)


def detect_intent(question: str) -> Intent:
    q = question.lower()
    if re.search(
        r"human[- ]verif|authoritative|follow[- ]?up|needs? (to be )?verif|requires? verif", q
    ):
        return Intent.HUMAN_VERIFICATION
    if re.search(r"low[- ]confidence|confidence|uncertain|unsure", q):
        return Intent.LOW_CONFIDENCE
    if re.search(r"missing|not provided|outstanding|\bincomplete\b|absent", q):
        return Intent.MISSING
    if re.search(r"evidence (supports?|for|behind)|supports? (this|the)|source of", q):
        return Intent.EVIDENCE
    if re.search(r"extract|read from|information .* from|what .* (say|show)s? .* (letter|slip|"
                 r"certificate|evidence|document|resume)", q):  # fmt: skip
        return Intent.EXTRACTED
    if re.search(r"date|period|joining|tenure", q) and re.search(r"mismatch|differ|discrepan", q):
        return Intent.DATE_MISMATCH
    if re.search(r"why|under review|review required|flagged|discrepan|mismatch", q):
        return Intent.WHY_REVIEW
    return Intent.GENERAL


def _doc_types(question: str) -> set[str]:
    q = question.lower()
    return {t for pattern, t in _DOC_WORDS if re.search(pattern, q)}


def _area_filter(question: str, chunks: Iterable[Chunk]) -> list[Chunk]:
    q = question.lower()
    subjects: set[str] = set()
    codes: set[str] = set()
    for pattern, subj, cds in _AREAS:
        if re.search(pattern, q):
            subjects |= subj
            codes |= cds
    items = list(chunks)
    if not subjects and not codes:
        return items
    return [
        c for c in items if c.attrs.get("subject_type") in subjects or c.attrs.get("code") in codes
    ]


def _lexical(question: str, chunks: list[Chunk], k: int = 8) -> list[Chunk]:
    words = {w for w in re.findall(r"[a-z0-9]+", question.lower()) if len(w) > 2}
    scored = [(len(words & c.tokens()), i, c) for i, c in enumerate(chunks)]
    return [c for s, _, c in sorted(scored, key=lambda x: (-x[0], x[1])) if s > 0][:k]


def retrieve(
    question: str, chunks: list[Chunk], discrepancy_id: uuid.UUID | None = None
) -> tuple[Intent, list[Chunk]]:
    intent = detect_intent(question)
    by_kind: dict[Kind, list[Chunk]] = {k: [c for c in chunks if c.kind == k] for k in Kind}
    picked: list[Chunk]
    if discrepancy_id is not None and intent in (
        Intent.EVIDENCE,
        Intent.GENERAL,
        Intent.WHY_REVIEW,
    ):
        target = str(discrepancy_id)
        picked = [c for c in chunks if c.discrepancy_id == target
                  and c.kind in (Kind.DISCREPANCY, Kind.EVIDENCE)]  # fmt: skip
        return (Intent.EVIDENCE if picked else intent), picked
    if intent == Intent.MISSING:
        picked = [c for c in by_kind[Kind.REQUIREMENT] if not c.attrs.get("provided")]
        picked += [c for c in by_kind[Kind.DISCREPANCY] if c.attrs.get("code") in MISSING_CODES]
    elif intent == Intent.DATE_MISMATCH:
        picked = [c for c in by_kind[Kind.DISCREPANCY] if c.attrs.get("code") in DATE_CODES]
    elif intent == Intent.LOW_CONFIDENCE:
        picked = [
            c
            for c in by_kind[Kind.FIELD]
            if c.attrs.get("has_value") and c.attrs.get("confidence", 1) < LOW_CONFIDENCE
        ]
        picked += [c for c in by_kind[Kind.DISCREPANCY]
                   if c.attrs.get("code") == "LOW_EXTRACTION_CONFIDENCE"]  # fmt: skip
    elif intent == Intent.EXTRACTED:
        types = _doc_types(question)
        picked = [c for c in by_kind[Kind.FIELD]
                  if (not types or c.attrs.get("document_type") in types)]  # fmt: skip
    elif intent == Intent.HUMAN_VERIFICATION:
        picked = by_kind[Kind.VERIFICATION]
    elif intent == Intent.EVIDENCE:
        topic = _topic_codes(question)
        parents = [c for c in by_kind[Kind.DISCREPANCY]
                   if not topic or c.attrs.get("code") in topic]  # fmt: skip
        parents = _area_filter(question, parents) or parents
        keep = {c.id for c in parents}
        picked = [c for c in chunks if c.kind == Kind.EVIDENCE and c.attrs.get("parent") in keep]
        picked = parents + picked if parents else []
    elif intent == Intent.WHY_REVIEW:
        open_items = [c for c in by_kind[Kind.DISCREPANCY] if c.attrs.get("state") != "RESOLVED"]
        picked = _area_filter(question, open_items)
        topic = _topic_codes(question)
        if topic:
            picked = [c for c in picked if c.attrs.get("code") in topic] or picked
    else:
        picked = _lexical(question, chunks)
    return intent, picked[:MAX_CHUNKS]


def _topic_codes(question: str) -> set[str]:
    q = question.lower()
    out: set[str] = set()
    for pattern, codes in _TOPIC_CODES:
        if re.search(pattern, q):
            out |= codes
    return out
