"""Human-readable, per-organization sequential identifiers (e.g. CAND-00042, BGV-2026-00007)."""

from __future__ import annotations

import uuid

from sqlalchemy import BigInteger, cast, func, select, text
from sqlalchemy.orm import InstrumentedAttribute, Session


def next_code(
    db: Session,
    org_id: uuid.UUID,
    column: InstrumentedAttribute[str],
    org_column: InstrumentedAttribute[uuid.UUID],
    prefix: str,
    width: int = 5,
) -> str:
    """Next ``{prefix}{n:0width}`` for the organization.

    A transaction-scoped advisory lock serialises concurrent creators for the same prefix; the
    unique constraint remains the final guard.
    """
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"verifyai.code:{org_id}:{prefix}"},
    )
    current = db.execute(
        select(func.max(cast(func.substr(column, len(prefix) + 1), BigInteger))).where(
            org_column == org_id, column.regexp_match(f"^{prefix}[0-9]+$")
        )
    ).scalar_one()
    return f"{prefix}{(current or 0) + 1:0{width}d}"
