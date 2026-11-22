from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DISCLAIMER = (
    "Answers are generated from this case's candidate-provided information and submitted "
    "evidence only. They are preliminary, are not authoritative verification and are not hiring "
    "advice."
)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=500)
    discrepancy_id: uuid.UUID | None = Field(
        default=None, description="Ask about one discrepancy (e.g. 'What evidence supports it?')."
    )

    @field_validator("question")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if any(not ch.isprintable() for ch in v):
            raise ValueError("Contains characters that are not allowed")
        if len(v) < 3:
            raise ValueError("Ask a question")
        return v


class EvidenceCitation(BaseModel):
    id: str
    kind: str
    label: str
    document_id: str | None
    field_id: str | None
    discrepancy_id: str | None


class ClaimOut(BaseModel):
    text: str
    evidence: list[EvidenceCitation] = Field(min_length=1)


class AssistantAnswer(BaseModel):
    id: uuid.UUID
    question: str
    status: Literal["ANSWERED", "NO_EVIDENCE", "REFUSED"]
    intent: str
    message: str
    claims: list[ClaimOut]
    generated_by: Literal["AI", "TEMPLATE", "NONE"]
    model: str
    prompt_version: str
    dropped_claims: int
    asked_by_name: str | None
    created_at: datetime
    disclaimer: str = DISCLAIMER
