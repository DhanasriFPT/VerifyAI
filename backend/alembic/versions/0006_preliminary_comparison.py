"""Milestone 5: preliminary comparison runs and discrepancies.

Additive only (no existing table is altered). Both tables are tenant-scoped (RLS), insert-only
for the application role and write-once by trigger. A discrepancy cannot be stored without at
least one evidence reference (CHECK constraint).

Revision ID: 0006_preliminary_comparison
Revises: 0005_document_intelligence
Create Date: 2026-11-19
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0006_preliminary_comparison"
down_revision: str | None = "0005_document_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
JSONB = pg.JSONB
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")

OUTCOMES = ("NO_MISMATCH_DETECTED", "REVIEW_REQUIRED", "INCOMPLETE")
TRIGGERS = ("EXTRACTION_REVIEW_COMPLETED", "RERUN")
IMPACTS = ("REVIEW_REQUIRED", "INCOMPLETE")
SUBJECTS = ("CASE", "PROFILE", "EMPLOYMENT", "EDUCATION", "DOCUMENT")
CODES = (
    "MISSING_DOCUMENT", "MISSING_FIELD", "LOW_EXTRACTION_CONFIDENCE", "NAME_MISMATCH",
    "EMPLOYER_NAME_MISMATCH", "EMPLOYEE_ID_MISMATCH", "DESIGNATION_MISMATCH",
    "EMPLOYMENT_START_DATE_MISMATCH", "EMPLOYMENT_END_DATE_MISMATCH", "EMPLOYMENT_GAP",
    "EMPLOYMENT_OVERLAP", "INSTITUTION_MISMATCH", "DEGREE_MISMATCH", "SPECIALIZATION_MISMATCH",
    "GRADUATION_YEAR_MISMATCH", "UAN_EMPLOYER_MISMATCH", "UAN_PERIOD_MISMATCH",
    "CROSS_DOCUMENT_MISMATCH",
)  # fmt: skip
TABLES = ("comparison_runs", "discrepancies")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.create_table(
        "comparison_runs",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("run_no", sa.Integer, nullable=False),
        sa.Column("ruleset_version", sa.String(32), nullable=False),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("summary", JSONB, nullable=False),
        sa.Column("matrix", JSONB, nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("triggered_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(f"outcome IN ({_in(OUTCOMES)})", name="outcome"),
        sa.CheckConstraint(f"trigger IN ({_in(TRIGGERS)})", name="trigger"),
        sa.UniqueConstraint("case_id", "run_no", name="uq_comparison_runs_case_id_run_no"),
    )
    op.create_index("ix_comparison_runs_case_id", "comparison_runs", ["case_id"])

    op.create_table(
        "discrepancies",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("run_id", UUID, sa.ForeignKey("comparison_runs.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("impact", sa.String(32), nullable=False),
        sa.Column("subject_type", sa.String(16), nullable=False),
        sa.Column("subject_id", sa.String(64)),
        sa.Column("field_name", sa.String(64)),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("explanation", sa.Text, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(f"code IN ({_in(CODES)})", name="code"),
        sa.CheckConstraint(f"impact IN ({_in(IMPACTS)})", name="impact"),
        sa.CheckConstraint(f"subject_type IN ({_in(SUBJECTS)})", name="subject_type"),
        sa.CheckConstraint(
            "jsonb_typeof(evidence) = 'array' AND jsonb_array_length(evidence) >= 1",
            name="evidence_required",
        ),
        sa.UniqueConstraint("run_id", "position", name="uq_discrepancies_run_id_position"),
    )
    op.create_index("ix_discrepancies_case_id", "discrepancies", ["case_id"])
    op.create_index("ix_discrepancies_run_id", "discrepancies", ["run_id"])

    for table in TABLES:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")
        # Reuses the M4 write-once trigger function.
        op.execute(
            f"CREATE TRIGGER {table}_write_once BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
        )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop comparison history. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after a backup."
        )
    for table in reversed(TABLES):
        op.drop_table(table)
