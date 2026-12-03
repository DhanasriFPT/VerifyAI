"""What every agent implements, and the checks every agent result goes through.

An agent receives a read-only snapshot and returns a result. It gets no database session, so it
cannot change a case, and one agent's failure cannot undo another agent's work.
"""

from __future__ import annotations

import re
import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from verifyai.ai.language_policy import find_violations
from verifyai.modules.agents.domain import TWO_SOURCE_LABELS, AgentStatus, AgentType, FindingLabel
from verifyai.modules.agents.readings import DocumentReading
from verifyai.modules.discrepancies.rules import CaseEvidence, EvidenceRef


class AgentOutputError(Exception):
    """The result broke a rule (wording or missing evidence); it is not stored."""


@dataclass(frozen=True)
class AgentFinding:
    check: str  # e.g. GRADUATION_YEAR
    label: FindingLabel
    explanation: str
    evidence: tuple[EvidenceRef, ...]
    field_name: str | None = None
    subject_type: str | None = None
    subject_id: str | None = None
    recommendation: str | None = None
    confidence: float | None = None
    discrepancy_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        need = 2 if self.label in TWO_SOURCE_LABELS else 1
        if len(self.evidence) < need:
            raise AgentOutputError(f"A {self.label.value} finding needs {need} evidence source(s)")
        if not self.check.strip() or not self.explanation.strip():
            raise AgentOutputError("A finding needs a check and an explanation")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise AgentOutputError("Confidence must be between 0 and 1")


@dataclass(frozen=True)
class AgentResult:
    status: AgentStatus
    summary: str
    findings: tuple[AgentFinding, ...] = ()
    output: Mapping[str, Any] = field(default_factory=dict)  # agent-specific JSON
    error: str | None = None  # exception class name only, never its message
    model: str | None = None  # model(s) that produced the input, when one was involved


@dataclass(frozen=True)
class AgentContext:
    case_id: uuid.UUID
    evidence: CaseEvidence
    results: Mapping[AgentType, AgentResult] = field(default_factory=dict)
    readings: tuple[DocumentReading, ...] = ()


class Agent(ABC):
    type: AgentType
    version: str
    model: str | None = None  # None: fixed rules, no model involved

    @abstractmethod
    def run(self, ctx: AgentContext) -> AgentResult: ...


def _prose(text: str, values: list[str]) -> str:
    """The agent's own words: a quoted evidence value (an employer name) is not its claim."""
    for v in sorted(values, key=len, reverse=True):
        for quoted in (f'"{v}"', f"“{v}”"):
            text = text.replace(quoted, '""')
    return text


_DATA_KEYS = frozenset(
    {"fields", "values", "candidate_value", "evidence_value", "value_a", "value_b"}
)
# Opinions about a document or a person are never a finding; evidence is.
_OPINION = re.compile(r"\bsuspicious\b|\bsuspect\w*\b|\bAI (thinks|believes|feels)\b", re.I)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        # These keys hold submitted values: data, not the agent's wording.
        return [s for k, v in value.items() if k not in _DATA_KEYS for s in _strings(v)]
    if isinstance(value, list | tuple):
        return [s for v in value for s in _strings(v)]
    return []


def _data(value: Any, inside: bool = False) -> list[str]:
    """The submitted values an output carries (they may be quoted in explanations)."""
    if isinstance(value, str):
        return [value] if inside and value else []
    if isinstance(value, Mapping):
        return [s for k, v in value.items() for s in _data(v, inside or k in _DATA_KEYS)]
    if isinstance(value, list | tuple):
        return [s for v in value for s in _data(v, inside)]
    return []


def check_result(result: AgentResult, submitted: tuple[str, ...] = ()) -> AgentResult:
    """Refuse wording VerifyAI must never use (official verification, hiring, accusations).

    ``submitted``: what the candidate entered (an explanation may quote it)."""
    values = [e.value for f in result.findings for e in f.evidence if e.value]
    values += [*_data(result.output), *submitted]
    texts = [result.summary, *_strings(result.output)]
    for f in result.findings:
        texts += [f.explanation, f.recommendation or ""]
    prose = [_prose(t, values) for t in texts]
    codes = {v.code for t in prose for v in find_violations(t)}
    if any(_OPINION.search(t) for t in prose):
        codes.add("OPINION")
    if codes:
        raise AgentOutputError(f"Wording not allowed: {sorted(codes)}")
    return result
