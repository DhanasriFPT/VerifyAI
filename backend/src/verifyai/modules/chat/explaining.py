"""Plain-language explanations written by a model, kept only where the evidence supports them.

The model gets the question and a few evidence lines, and returns claims that cite those lines.
Facts, values and suggestions never come from the model. A claim is dropped when it

* cites nothing, or anything it was not given;
* contains a number, a number word or a name that is not in the cited lines;
* breaks the language policy or judges a person.

When the model fails, the answer is complete without it.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from verifyai.ai.base import AIError, AIRequest, AITask, wrap_untrusted
from verifyai.ai.gateway import AIGateway
from verifyai.ai.language_policy import find_violations
from verifyai.modules.chat.evidence import Item
from verifyai.modules.chat.intents import ChatIntent
from verifyai.modules.chat.prompts import INSTRUCTIONS, PROMPT_VERSION
from verifyai.modules.chat.safety import has_markup, redact
from verifyai.modules.chat.schemas import Explanation

logger = logging.getLogger("verifyai.chat")

MAX_CLAIMS = 8
UNAVAILABLE = (
    "AI explanation is temporarily unavailable. You can still use the recorded data shown here."
)

_JUDGEMENT = re.compile(
    r"\b(hire|hiring|recommend\w*|should|must|suspicio\w*|misrepresent\w*|intent(ion)?\w*|"
    r"deliberate\w*|dishonest\w*|criminal\w*|unsafe|suitable|unsuitable|eligib\w*|ineligib\w*|"
    r"clear(ed)? (the )?candidate|trust\w*|risk\w*|false(ly)?|lie[sd]?|mislead\w*|conceal\w*|"
    r"officially|confirmed|proves?|proven)\b",
    re.IGNORECASE,
)
_NUMBER_WORDS = frozenset(
    "two three four five six seven eight nine ten eleven twelve hundred thousand half".split()  # noqa: SIM905
)
# Words that may start a sentence, or are ordinary product words, without being in the evidence.
_ORDINARY = frozenset(
    "the a an this that these those in on for both candidate candidates document "  # noqa: SIM905
    "documents evidence it its there human manual name names employer employment "
    "education start end date dates designation degree institution information not no "
    "some one entered extracted values value potential mismatch discrepancy review "
    "required requires according however while and but also as from by to of is are was "
    "were job title letter report comparison recorded each bgv uan epfo ai id hr verifyai ".split()
)


class ClaimOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=3, max_length=500)
    evidence_ids: list[str] = Field(min_length=1, max_length=10)


class ExplanationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[ClaimOut] = Field(default_factory=list, max_length=MAX_CLAIMS)


@dataclass(frozen=True)
class Result:
    explanations: list[Explanation] = field(default_factory=list)
    model: str | None = None
    provider: str | None = None
    prompt_version: str | None = None
    token_usage: dict[str, Any] | None = None
    dropped: int = 0
    error_code: str | None = None


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text)


def is_grounded(text: str, evidence: str) -> bool:
    """Every number and every name in ``text`` occurs in the cited evidence."""
    known = {w.lower() for w in _words(evidence)}
    for w in _words(text):
        low = w.lower()
        special = any(ch.isdigit() for ch in w) or low in _NUMBER_WORDS or w[0].isupper()
        if special and low not in known and low not in _ORDINARY:
            return False
    return True


def keep(claims: Sequence[ClaimOut], items: Sequence[Item]) -> list[Explanation]:
    allowed = {i.id: i for i in items}
    out = []
    for c in claims:
        ids = list(dict.fromkeys(c.evidence_ids))
        text = " ".join(c.text.split())
        if any(i not in allowed for i in ids) or has_markup(c.text):
            continue
        cited = [allowed[i] for i in ids]
        evidence = " ".join(f"{i.label} {i.text}" for i in cited)
        if find_violations(text) or _JUDGEMENT.search(text) or not is_grounded(text, evidence):
            continue
        sources = list(dict.fromkeys(i.source.source_id for i in cited))
        out.append(Explanation(text=text, source_ids=sources))
    return out


def build_request(intent: ChatIntent, question: str, items: Sequence[Item]) -> AIRequest:
    # One line per item; item text is single-line, so it cannot start a line with another id.
    lines = "\n".join(f"[{i.id}] {i.text}" for i in items)
    return AIRequest(
        task=AITask.CHAT_EXPLANATION,
        prompt_version=PROMPT_VERSION,
        instructions=INSTRUCTIONS,
        structured_input={
            "question": redact(question),
            "topic": intent.value,
            "evidence_ids": [i.id for i in items],
        },
        untrusted_content=wrap_untrusted(lines),
    )


def explain(gateway: AIGateway, intent: ChatIntent, question: str, items: Sequence[Item]) -> Result:
    request = build_request(intent, question, items)
    provider, model = gateway.provider.name, gateway.provider.model_id
    try:
        result = gateway.run(request, ExplanationOutput)
    except AIError as exc:
        # Class name only: a message could quote case data.
        logger.warning("chat_explanation_failed", extra={"error": type(exc).__name__})
        return Result(
            provider=provider, model=model, prompt_version=PROMPT_VERSION,
            error_code=type(exc).__name__,
        )  # fmt: skip
    kept = keep(result.value.claims, items)
    return Result(
        explanations=kept, provider=provider, model=model, prompt_version=PROMPT_VERSION,
        token_usage=result.response.token_usage, dropped=len(result.value.claims) - len(kept),
    )  # fmt: skip
