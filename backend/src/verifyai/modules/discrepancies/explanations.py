"""AI explanations of already-detected discrepancies.

The comparison engine (``rules.py``) is the authority: it decides *what* differs. The AI only
words a neutral explanation of a discrepancy, or of all discrepancies in one matrix section.

Data minimisation: the AI receives discrepancy codes, field names and the *types* of the sources
involved - never candidate values, names or document text. There is therefore no untrusted
content in the request and nothing personal for the model to repeat or misstate.

Safety: the gateway validates the output schema and the product language policy. On top of that,
explanations must state that human review is required and must not contain judgemental words.
Anything refused is replaced by the deterministic template (stored with ``source='TEMPLATE'``
and the reason), so a failing model never blocks the review and never shows unchecked prose.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from verifyai.ai.base import AIError, AIRequest, AITask
from verifyai.ai.gateway import AIGateway, LanguagePolicyError
from verifyai.ai.language_policy import find_violations
from verifyai.ai.mock import MockAIProvider
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.discrepancies.rules import ROW_LABELS, DiscrepancyCode

PROMPT_VERSION = "disc-explain-v1"
REQUIRED_SENTENCE = "Human review is required."

INSTRUCTIONS = (
    "You assist a preliminary background-verification review. A deterministic rule engine has "
    "already detected the discrepancies described in the structured input; do not add, remove "
    "or reassess any. Write a short, neutral explanation in plain English of what differs and "
    "between which sources, then end with the sentence 'Human review is required.' Describe "
    "only what differs. Never state or imply intent, honesty, wrongdoing, whether a document is "
    "authentic, pass/fail, rejection, hiring decisions or risk. Do not speculate about "
    "causes and do not recommend an outcome. Respond only with JSON matching the schema."
)

# Judgemental wording that is outside the product boundary for explanations, in addition to the
# global language policy (``verifyai.ai.language_policy``), which covers the core prohibited terms.
_JUDGEMENTAL = re.compile(
    r"\b(should|recommend\w*|suspicio\w*|misrepresent\w*|intent\w*|deliberate\w*|false(ly)?|"
    r"mislead\w*|untrue|dishonest\w*|conceal\w*|hid(e|den|ing)|tamper\w*|doctored)\b",
    re.IGNORECASE,
)


class ExplanationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explanation: str = Field(min_length=20, max_length=600)


# --- input building (no candidate values) ------------------------------------------------------


@dataclass(frozen=True)
class ExplainItem:
    code: str
    field_name: str | None
    sources: tuple[str, ...]  # "CANDIDATE_DECLARED" or an EvidenceType value, or "REQUIREMENT:<t>"

    def as_input(self) -> dict[str, Any]:
        return {"code": self.code, "field": self.field_name, "sources": list(self.sources)}


def item_from_evidence(
    code: str, field_name: str | None, evidence: Iterable[dict[str, Any]]
) -> ExplainItem:
    sources: list[str] = []
    for e in evidence:
        if e.get("source") == "DOCUMENT" and e.get("document_type"):
            s = str(e["document_type"])
        elif e.get("source") == "REQUIREMENT" and e.get("document_type"):
            s = f"REQUIREMENT:{e['document_type']}"
        else:
            s = "CANDIDATE_DECLARED"
        if s not in sources:
            sources.append(s)
    return ExplainItem(code, field_name, tuple(sources))


# --- deterministic wording (template, also used by the offline mock model) --------------------

_ASPECT_BY_CODE = {
    DiscrepancyCode.NAME_MISMATCH: "name",
    DiscrepancyCode.NAME_VARIATION: "name",
    DiscrepancyCode.EMPLOYER_NAME_MISMATCH: "employer name",
    DiscrepancyCode.UAN_EMPLOYER_MISMATCH: "employer name",
    DiscrepancyCode.EMPLOYEE_ID_MISMATCH: "employee ID",
    DiscrepancyCode.DESIGNATION_MISMATCH: "designation",
    DiscrepancyCode.EMPLOYMENT_START_DATE_MISMATCH: "employment period",
    DiscrepancyCode.EMPLOYMENT_END_DATE_MISMATCH: "employment period",
    DiscrepancyCode.UAN_PERIOD_MISMATCH: "employment period",
    DiscrepancyCode.INSTITUTION_MISMATCH: "institution",
    DiscrepancyCode.DEGREE_MISMATCH: "degree",
    DiscrepancyCode.SPECIALIZATION_MISMATCH: "specialization",
    DiscrepancyCode.GRADUATION_YEAR_MISMATCH: "graduation year",
}
_SHORT_LABELS = {EvidenceType.UAN_EPFO_EVIDENCE: "UAN/EPFO evidence"}


def _doc_label(t: str) -> str:
    try:
        et = EvidenceType(t)
    except ValueError:
        return "document"
    return _SHORT_LABELS.get(et, EVIDENCE_CATALOGUE[et][1].lower())


def _join(words: Sequence[str]) -> str:
    unique = list(dict.fromkeys(words))
    if len(unique) <= 1:
        return unique[0] if unique else ""
    return ", ".join(unique[:-1]) + " and " + unique[-1]


def _aspect(item: ExplainItem) -> str:
    try:
        aspect = _ASPECT_BY_CODE.get(DiscrepancyCode(item.code))
    except ValueError:
        aspect = None
    if aspect:
        return aspect
    label = ROW_LABELS.get(item.field_name or "", item.field_name or "information")
    if label.startswith("UAN"):
        return "UAN"
    # Lower-case ordinary words but keep acronyms ("Employee ID" -> "employee ID").
    return " ".join(w if w.isupper() and len(w) > 1 else w.lower() for w in label.split())


def _documents(items: Iterable[ExplainItem]) -> list[str]:
    return [_doc_label(s) for i in items for s in i.sources if s != "CANDIDATE_DECLARED"
            and not s.startswith("REQUIREMENT:")]  # fmt: skip


_MISMATCH = {c.value for c in _ASPECT_BY_CODE} | {DiscrepancyCode.CROSS_DOCUMENT_MISMATCH.value}


def _mismatch_sentence(items: Sequence[ExplainItem]) -> str:
    aspects = [_aspect(i) for i in items]
    docs = _documents(items)
    declared = any("CANDIDATE_DECLARED" in i.sources for i in items)
    verb = "differ" if len(set(aspects)) > 1 else "differs"
    what = _join(aspects)
    where = _join(docs) or "documents"
    if declared:
        return (
            f"The candidate-declared {what} {verb} from the information extracted from the "
            f"submitted {where}."
        )
    if docs and len(set(docs)) == 1 and len(docs) > 1:
        where = f"{docs[0]} copies"
    return f"The {what} {verb} between the submitted {where}."


def _other_sentence(item: ExplainItem) -> str:
    code = item.code
    docs = _documents([item])
    doc = _join(docs) or "document"
    if code == DiscrepancyCode.MISSING_DOCUMENT:
        req = [s.split(":", 1)[1] for s in item.sources if s.startswith("REQUIREMENT:")]
        name = _doc_label(req[0]) if req else "document"
        return f"A required {name} was not provided, so this part of the review is incomplete."
    if code == DiscrepancyCode.MISSING_FIELD:
        return (
            f"The {_aspect(item)} could not be found in the submitted {doc}, so this comparison "
            "is incomplete."
        )
    if code == DiscrepancyCode.LOW_EXTRACTION_CONFIDENCE:
        return (
            f"Information in the submitted {doc} could not be read with enough confidence for an "
            "automated comparison."
        )
    if code == DiscrepancyCode.EMPLOYMENT_GAP:
        return (
            "There is a gap between two declared employments. A gap is not a discrepancy by "
            "itself and may have an ordinary explanation."
        )
    if code == DiscrepancyCode.EMPLOYMENT_OVERLAP:
        return "Two declared employment periods overlap."
    return "The sources for this item do not agree."


def template_explanation(items: Sequence[ExplainItem]) -> str:
    """Neutral wording for one discrepancy or a group (a matrix section)."""
    mismatches = [i for i in items if i.code in _MISMATCH]
    others = [i for i in items if i.code not in _MISMATCH]
    sentences: list[str] = []
    if mismatches:
        sentences.append(_mismatch_sentence(mismatches))
    for i in others:
        s = _other_sentence(i)
        if s not in sentences:
            sentences.append(s)
    sentences.append(REQUIRED_SENTENCE)
    return " ".join(sentences)


def mock_explain(request: AIRequest) -> dict[str, Any]:
    """Offline deterministic stand-in for a model (uses the template wording)."""
    items = [
        ExplainItem(str(i["code"]), i.get("field"), tuple(i.get("sources", [])))
        for i in request.structured_input.get("discrepancies", [])
    ]
    return {"explanation": template_explanation(items)}


def register_mock_handlers(provider: MockAIProvider) -> None:
    provider.register(AITask.EXPLAIN_DISCREPANCY, mock_explain)


# --- generation --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Explanation:
    text: str
    source: str  # "AI" | "TEMPLATE"
    provider: str
    model_id: str
    prompt_version: str
    input_sha256: str
    fallback_reason: str | None = None


def check_explanation(text: str) -> str | None:
    """Reason the text is refused, or None when acceptable."""
    if find_violations(text):
        return "language_policy"
    if _JUDGEMENTAL.search(text):
        return "judgemental_wording"
    if REQUIRED_SENTENCE.lower() not in text.lower():
        return "missing_human_review_statement"
    return None


def explain(gateway: AIGateway, items: Sequence[ExplainItem], scope: str) -> Explanation:
    request = AIRequest(
        task=AITask.EXPLAIN_DISCREPANCY,
        prompt_version=PROMPT_VERSION,
        instructions=INSTRUCTIONS,
        structured_input={"scope": scope, "discrepancies": [i.as_input() for i in items]},
    )
    digest = request.input_digest()
    reason: str | None
    try:
        result = gateway.run(request, ExplanationOutput, prose_fields=("explanation",))
        text = " ".join(result.value.explanation.split())
        reason = check_explanation(text)
        if reason is None:
            r = result.response
            return Explanation(text, "AI", r.provider, r.model_id, r.prompt_version, digest)
    except LanguagePolicyError:
        reason = "language_policy"
    except AIError:
        reason = "ai_unavailable_or_invalid"
    return Explanation(
        template_explanation(items), "TEMPLATE", "verifyai", "template-v1", PROMPT_VERSION, digest,
        reason,
    )  # fmt: skip
