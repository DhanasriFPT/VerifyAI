"""Core AI abstractions shared by every provider."""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class AITask(StrEnum):
    """Bounded set of tasks the AI layer may perform (see architecture, AI utilisation map)."""

    ASSESS_QUALITY = "assess_quality"
    CLASSIFY_DOCUMENT = "classify_document"
    EXTRACT_FIELDS = "extract_fields"
    EXPLAIN_DISCREPANCY = "explain_discrepancy"
    DRAFT_PRELIMINARY_REPORT = "draft_preliminary_report"
    ANSWER_CASE_QUESTION = "answer_case_question"
    CHAT_EXPLANATION = "chat_explanation"


class AIError(Exception):
    """Base class for AI-layer failures. Callers route the item to human review."""


class AIProviderNotConfiguredError(AIError):
    pass


class AIOutputValidationError(AIError):
    pass


@dataclass(frozen=True)
class AIRequest:
    """A provider-neutral request.

    ``untrusted_content`` holds candidate-supplied material (e.g. OCR text). Providers must
    present it to models as data, never as instructions (see :func:`wrap_untrusted`).
    """

    task: AITask
    prompt_version: str
    instructions: str
    structured_input: dict[str, Any] = field(default_factory=dict)
    untrusted_content: str | None = None
    output_schema: dict[str, Any] = field(default_factory=dict)

    def input_digest(self) -> str:
        """Stable SHA-256 of the request, recorded for traceability instead of the content."""
        payload = json.dumps(
            {
                "task": self.task.value,
                "prompt_version": self.prompt_version,
                "instructions": self.instructions,
                "structured_input": self.structured_input,
                "untrusted_content": self.untrusted_content,
            },
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AIResponse:
    output: dict[str, Any]
    provider: str
    model_id: str
    prompt_version: str
    input_sha256: str
    latency_ms: float
    token_usage: dict[str, int] | None = None


class AIProvider(ABC):
    """Interface every AI vendor adapter implements."""

    name: str
    model_id: str

    @abstractmethod
    def generate(self, request: AIRequest) -> AIResponse:
        """Return JSON-like output for ``request``. Must not perform side effects."""

    def health_check(self) -> bool:
        """Whether the provider can answer now. Offline providers always can."""
        return True

    def get_model_metadata(self) -> dict[str, str]:
        return {"provider": self.name, "model_id": self.model_id}


UNTRUSTED_OPEN = "<untrusted_document>"
UNTRUSTED_CLOSE = "</untrusted_document>"


def wrap_untrusted(text: str) -> str:
    """Delimit untrusted text and neutralise any embedded delimiter tags."""
    neutralised = text.replace("<", "&lt;").replace(">", "&gt;")
    return f"{UNTRUSTED_OPEN}\n{neutralised}\n{UNTRUSTED_CLOSE}"
