"""AI agents: runs, findings and the evidence behind each finding.

All three tables are append-only (SELECT and INSERT only, plus the write-once trigger) and
tenant-isolated (RLS). Agent activity is audited in the existing hash-chained audit log, so
there is no separate audit table.

Additive only.

Revision ID: 0023_ai_agents
Revises: 0022_zoho_webhooks
Create Date: 2026-12-02
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0023_ai_agents"
down_revision: str | None = "0022_zoho_webhooks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLES = ("ai_agent_runs", "ai_agent_findings", "ai_agent_evidence")


def _base() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "ai_agent_runs",
        *_base(),
        sa.Column("analysis_no", sa.Integer, nullable=False),
        sa.Column("agent_type", sa.String(24), nullable=False),
        sa.Column("agent_version", sa.String(48), nullable=False),
        sa.Column("model", sa.String(120)),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("output", pg.JSONB, nullable=False),
        sa.Column("error", sa.String(120)),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("trigger", sa.String(8), nullable=False),
        sa.Column("triggered_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "agent_type IN ('DOCUMENT', 'IDENTITY', 'EDUCATION', 'EMPLOYMENT', 'DISCREPANCY', "
            "'REVIEW_PRIORITY', 'REPORT')",
            name="agent_type",
        ),
        sa.CheckConstraint(
            "status IN ('COMPLETED', 'INSUFFICIENT_EVIDENCE', 'SKIPPED', 'ERROR')", name="status"
        ),
        sa.CheckConstraint("trigger IN ('RUN', 'RETRY')", name="trigger"),
        sa.CheckConstraint("(status = 'ERROR') = (error IS NOT NULL)", name="error"),
        sa.UniqueConstraint("case_id", "analysis_no", "agent_type"),
    )
    op.create_table(
        "ai_agent_findings",
        *_base(),
        sa.Column("run_id", UUID, sa.ForeignKey("ai_agent_runs.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("check_code", sa.String(64), nullable=False),
        sa.Column("label", sa.String(32), nullable=False),
        sa.Column("field_name", sa.String(64)),
        sa.Column("subject_type", sa.String(16)),
        sa.Column("subject_id", sa.String(64)),
        sa.Column("explanation", sa.Text, nullable=False),
        sa.Column("recommendation", sa.String(64)),
        sa.Column("confidence", sa.Float),
        sa.Column("discrepancy_id", UUID, sa.ForeignKey("discrepancies.id")),
        sa.CheckConstraint(
            "label IN ('MATCH', 'MINOR_VARIATION', 'DISCREPANCY', 'MISSING_EVIDENCE', "
            "'INSUFFICIENT_INFORMATION')",
            name="label",
        ),
        sa.CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence"),
        sa.UniqueConstraint("run_id", "position"),
    )
    op.create_index("ix_ai_agent_findings_run_id", "ai_agent_findings", ["run_id"])
    op.create_table(
        "ai_agent_evidence",
        *_base(),
        sa.Column("finding_id", UUID, sa.ForeignKey("ai_agent_findings.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("value", sa.Text),
        sa.Column("reference", pg.JSONB, nullable=False),
        sa.CheckConstraint(
            "source IN ('CANDIDATE_DECLARED', 'DOCUMENT', 'REQUIREMENT')", name="source"
        ),
        sa.UniqueConstraint("finding_id", "position"),
    )
    op.create_index("ix_ai_agent_evidence_finding_id", "ai_agent_evidence", ["finding_id"])
    for table in TABLES:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
        op.create_index(f"ix_{table}_case_id", table, ["case_id"])
        op.execute(
            f"CREATE TRIGGER {table}_write_once BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
        )
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the AI agent tables. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    for table in reversed(TABLES):
        op.drop_table(table)
