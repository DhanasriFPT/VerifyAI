"""Discrepancies: allow the NAME_VARIATION code.

A name that differs only by an initial or by word order (e.g. "Priya Sharma" / "Priya S Sharma")
is reported as NAME_VARIATION instead of NAME_MISMATCH - still REVIEW_REQUIRED, never a verdict.

Additive only: the allowed set grows; existing rows are unchanged.

Revision ID: 0019_name_variation_code
Revises: 0018_candidate_record_reviews
Create Date: 2026-11-30
"""

from __future__ import annotations

import os
from collections.abc import Sequence

from alembic import op

revision: str = "0019_name_variation_code"
down_revision: str | None = "0018_candidate_record_reviews"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODES_V1 = (
    "MISSING_DOCUMENT", "MISSING_FIELD", "LOW_EXTRACTION_CONFIDENCE", "NAME_MISMATCH",
    "EMPLOYER_NAME_MISMATCH", "EMPLOYEE_ID_MISMATCH", "DESIGNATION_MISMATCH",
    "EMPLOYMENT_START_DATE_MISMATCH", "EMPLOYMENT_END_DATE_MISMATCH", "EMPLOYMENT_GAP",
    "EMPLOYMENT_OVERLAP", "INSTITUTION_MISMATCH", "DEGREE_MISMATCH", "SPECIALIZATION_MISMATCH",
    "GRADUATION_YEAR_MISMATCH", "UAN_EMPLOYER_MISMATCH", "UAN_PERIOD_MISMATCH",
    "CROSS_DOCUMENT_MISMATCH",
)  # fmt: skip
CODES_V2 = (*CODES_V1, "NAME_VARIATION")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.drop_constraint("ck_discrepancies_code", "discrepancies")
    op.create_check_constraint("code", "discrepancies", f"code IN ({_in(CODES_V2)})")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to narrow the discrepancy codes. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after a backup (NAME_VARIATION rows must go first)."
        )
    op.drop_constraint("ck_discrepancies_code", "discrepancies")
    op.create_check_constraint("code", "discrepancies", f"code IN ({_in(CODES_V1)})")
