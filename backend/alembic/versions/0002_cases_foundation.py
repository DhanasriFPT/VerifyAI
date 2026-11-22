"""Milestone 1 dashboard foundation: candidates and preliminary BGV cases (tenant-isolated).

Additive only. Case creation/workflow endpoints arrive in Milestone 2; this schema lets the
dashboard and analyst queues report real counts.

Revision ID: 0002_cases_foundation
Revises: 0001_foundation
Create Date: 2026-11-18
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002_cases_foundation"
down_revision: str | None = "0001_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")

CASE_STATUSES = (
    "DRAFT", "INVITED", "CONSENT_PENDING", "INFORMATION_PENDING", "DOCUMENTS_PENDING",
    "AI_PROCESSING", "EXTRACTION_REVIEW", "PRELIMINARY_REVIEW", "CLARIFICATION_REQUIRED",
    "ANALYST_REVIEW", "READY_FOR_AUTHORITATIVE_VERIFICATION", "PRELIMINARY_REVIEW_COMPLETED",
    "CANCELLED",
)  # fmt: skip
OUTCOMES = ("INCOMPLETE", "REVIEW_REQUIRED", "NO_MISMATCH_DETECTED")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.create_table(
        "candidates",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("created_by", UUID),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
        sa.UniqueConstraint("organization_id", "email", name="uq_candidates_organization_id_email"),
    )
    op.create_index("ix_candidates_organization_id", "candidates", ["organization_id"])

    op.create_table(
        "bgv_cases",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("case_reference", sa.String(32), nullable=False),
        sa.Column("status", sa.String(48), nullable=False, server_default="DRAFT"),
        sa.Column("preliminary_outcome", sa.String(32)),
        sa.Column("assigned_analyst_id", UUID, sa.ForeignKey("users.id")),
        sa.Column(
            "status_changed_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW
        ),
        sa.Column("created_by", UUID),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint(f"status IN ({_in(CASE_STATUSES)})", name="status"),
        sa.CheckConstraint(
            f"preliminary_outcome IS NULL OR preliminary_outcome IN ({_in(OUTCOMES)})",
            name="preliminary_outcome",
        ),
        sa.UniqueConstraint(
            "organization_id", "case_reference", name="uq_bgv_cases_organization_id_case_reference"
        ),
    )
    op.create_index("ix_bgv_cases_candidate_id", "bgv_cases", ["candidate_id"])
    op.create_index(
        "ix_bgv_cases_organization_id_status", "bgv_cases", ["organization_id", "status"]
    )
    op.create_index("ix_bgv_cases_assigned_analyst_id", "bgv_cases", ["assigned_analyst_id"])

    for table in ("candidates", "bgv_cases"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        # No DELETE: case data is retained; deletion follows a governed retention workflow.
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop case tables. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after taking a backup."
        )
    op.drop_table("bgv_cases")
    op.drop_table("candidates")
