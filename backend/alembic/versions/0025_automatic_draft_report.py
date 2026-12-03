"""Automatic draft reports: values accepted by the system, and comparisons and report drafts that
no person started.

Additive only: checks are widened and "who did it" may be empty (the system). No row changes.

Revision ID: 0025_automatic_draft_report
Revises: 0024_automatic_ai_analysis
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0025_automatic_draft_report"
down_revision: str | None = "0024_automatic_ai_analysis"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REVIEW = (
    "'PENDING', 'APPROVED', 'EDITED', 'EXTRACTION_REJECTED', 'UNAVAILABLE', "
    "'AUTO_ACCEPTED', 'AUTO_EXCLUDED'"
)


def _check(table: str, name: str, condition: str) -> None:
    full = op.f(f"ck_{table}_{name}")
    op.drop_constraint(full, table, type_="check")
    op.create_check_constraint(full, table, condition)


def upgrade() -> None:
    _check("extracted_fields", "review_status", f"review_status IN ({REVIEW})")
    _check("field_reviews", "from_status", f"from_status IN ({REVIEW})")
    _check("field_reviews", "to_status", f"to_status IN ({REVIEW})")
    _check(
        "comparison_runs", "trigger",
        "trigger IN ('EXTRACTION_REVIEW_COMPLETED', 'RERUN', 'AUTOMATIC')",
    )  # fmt: skip
    op.alter_column("comparison_runs", "triggered_by", nullable=True)
    op.alter_column("preliminary_reports", "generated_by", nullable=True)


def downgrade() -> None:
    raise RuntimeError("Not reversible: automatic records are write-once.")
