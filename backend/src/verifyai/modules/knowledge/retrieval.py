"""Search in approved guides.

``KnowledgeRetriever`` is the interface: another search (for example embeddings) can replace the
PostgreSQL text search without changing the chat. Every implementation must apply the access
filter (organisation, approved, audience) *before* it compares any text.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Hit:
    document_id: str
    title: str
    version_no: int
    heading: str
    text: str
    score: float  # share of the question's words found in the part (0..1)


class KnowledgeRetriever(Protocol):
    def search(
        self, db: Session, organization_id: uuid.UUID, audience: str, question: str
    ) -> list[Hit]: ...


# Words (as PostgreSQL stems them) that say nothing about the topic.
_GENERIC = ["bgv", "verifyai", "pleas", "tell", "explain", "mean", "know", "need", "get", "want"]

# ``allowed`` is MATERIALIZED so that the access filter runs first, on its own.
_SEARCH = text(
    """
    WITH question AS (
        SELECT array(
            SELECT w FROM unnest(tsvector_to_array(to_tsvector('english', :question))) AS w
            WHERE w <> ALL(CAST(:generic AS text[]))
        ) AS words
    ),
    allowed AS MATERIALIZED (
        SELECT c.document_id, d.title, d.version_no, c.heading, c.chunk_text, c.chunk_index,
               c.search_vector
        FROM knowledge_chunks c
        JOIN knowledge_documents d ON d.id = c.document_id
        WHERE d.organization_id = :org AND d.status = 'APPROVED'
          AND d.audiences @> CAST(:audience AS jsonb)
    )
    SELECT a.document_id, a.title, a.version_no, a.heading, a.chunk_text,
           (SELECT count(*) FROM unnest(q.words) AS w
            WHERE w = ANY(tsvector_to_array(a.search_vector)))::float
               / cardinality(q.words) AS score,
           (SELECT count(*) FROM unnest(q.words) AS w
            WHERE w = ANY(tsvector_to_array(to_tsvector('english', a.heading)))) AS in_heading
    FROM allowed a CROSS JOIN question q
    WHERE cardinality(q.words) > 0
    ORDER BY score DESC, in_heading DESC, a.title, a.chunk_index
    LIMIT :limit
    """
)


class PostgresTextRetriever:
    def __init__(self, threshold: float, limit: int) -> None:
        self.threshold = threshold
        self.limit = limit

    def search(
        self, db: Session, organization_id: uuid.UUID, audience: str, question: str
    ) -> list[Hit]:
        rows = db.execute(
            _SEARCH,
            {
                "question": question, "generic": _GENERIC, "org": organization_id,
                "audience": json.dumps([audience]), "limit": self.limit,
            },
        ).all()  # fmt: skip
        if not rows:
            return []
        # Weak matches next to a strong one only distract.
        floor = max(self.threshold, 0.8 * rows[0].score)
        return [
            Hit(str(r.document_id), r.title, r.version_no, r.heading, r.chunk_text, r.score)
            for r in rows
            if r.score >= floor
        ]
