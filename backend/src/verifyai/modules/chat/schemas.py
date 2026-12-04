from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Hard limit; the configured limit (VERIFYAI_CHAT_MESSAGE_MAX_CHARS) can only be lower.
MAX_CHARS = 4000
DISCLAIMER = (
    "AI-assisted preliminary help. It can be incomplete. People make every decision about a case."
)


class Confidence(StrEnum):
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- the assistant's reply ----------------------------------------------------------------------


class Citation(_Strict):
    source_id: str = Field(max_length=64)
    display_label: str = Field(max_length=200)
    source_type: str = Field(max_length=24)


class Fact(_Strict):
    """Recorded application data."""

    text: str = Field(min_length=1, max_length=500)
    source_id: str
    source_type: str


class Discrepancy(_Strict):
    field: str
    entered_value: str
    evidence_value: str
    explanation: str
    source_id: str
    source_type: str
    requires_human_review: Literal[True] = True


class Explanation(_Strict):
    """Words written by an AI model about the cited sources."""

    text: str = Field(min_length=1, max_length=500)
    source_ids: list[str] = Field(min_length=1)


class SuggestedAction(_Strict):
    """A recommendation. The assistant never carries it out."""

    label: str = Field(min_length=1, max_length=120)
    reason: str = Field(max_length=300)
    link: str | None = Field(default=None, pattern=r"^/[A-Za-z0-9][A-Za-z0-9/_?=&-]*$")
    requires_confirmation: Literal[True] = True


class Reply(_Strict):
    answer: str = Field(min_length=1, max_length=2000)
    facts: list[Fact] = []
    discrepancies: list[Discrepancy] = []
    explanations: list[Explanation] = []
    suggested_actions: list[SuggestedAction] = []
    citations: list[Citation] = []
    confidence: Confidence
    warning: str | None = None
    generated_by: Literal["RULES", "AI"] = "RULES"


# --- API ----------------------------------------------------------------------------------------


class ConversationCreate(_Strict):
    case_id: uuid.UUID | None = None


class CandidateConversationCreate(_Strict):
    """Empty: a candidate's case always comes from their session."""


class ConversationUpdate(_Strict):
    status: Literal["ARCHIVED"]


class MessageCreate(_Strict):
    content: str = Field(min_length=1, max_length=MAX_CHARS)

    @field_validator("content")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if any(not ch.isprintable() for ch in v):
            raise ValueError("Contains characters that are not allowed")
        if len(v) < 2:
            raise ValueError("Ask a question")
        return v


class FeedbackIn(_Strict):
    rating: Literal["UP", "DOWN"]
    reason: Literal["WRONG", "INCOMPLETE", "UNCLEAR", "OTHER"] | None = None
    comment: str | None = Field(default=None, max_length=500)


class CaseContext(BaseModel):
    id: uuid.UUID
    reference: str
    candidate_name: str


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    case: CaseContext | None
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    sender: Literal["USER", "ASSISTANT"]
    type: Literal["QUESTION", "ANSWER", "HELP", "REFUSAL", "NO_EVIDENCE"]
    content: str
    reply: Reply | None
    intent: str | None
    created_at: datetime
    feedback: Literal["UP", "DOWN"] | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    disclaimer: str = DISCLAIMER


class MessageResult(BaseModel):
    conversation: ConversationOut
    question: MessageOut
    answer: MessageOut


class SuggestionsOut(BaseModel):
    prompts: list[str]
    case: CaseContext | None = Field(description="Null when the caller may not ask about it.")
    disclaimer: str = DISCLAIMER
    max_chars: int
