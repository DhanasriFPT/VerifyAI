"""Document screening runs and findings (append-only, versioned).

Adds ``document_screening_runs`` (one row per screening of a document version; re-screening
creates run_no + 1) and ``document_screening_findings``. Both are tenant-isolated with row-level
security, the app role may only SELECT and INSERT, and the existing write-once trigger blocks
UPDATE and DELETE so earlier runs always remain available. Additive only.

Revision ID: 0012_document_screening
Revises: 0011_manual_invite_links
Create Date: 2026-11-22
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0012_document_screening"
down_revision: str | None = "0011_manual_invite_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
JSONB = pg.JSONB
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")
TZ = sa.DateTime(timezone=True)
TABLES = ("document_screening_runs", "document_screening_findings")

STATUSES = "'COMPLETED', 'COMPLETED_WITH_ERRORS', 'FAILED'"
TRIGGERS = "'PROCESSING', 'RERUN', 'BACKFILL'"
RESULTS = (
    "'NO_SUSPICIOUS_INDICATORS_DETECTED', 'SUSPICIOUS_INDICATORS_DETECTED', "
    "'MANUAL_REVIEW_REQUIRED', 'INSUFFICIENT_EVIDENCE', 'ANALYSIS_NOT_AVAILABLE'"
)
SEVERITIES = "'INFORMATIONAL', 'LOW', 'MEDIUM', 'HIGH'"


def _common() -> list[sa.Column[object]]:
    return [
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "document_screening_runs",
        *_common(),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        sa.Column("version_id", UUID, sa.ForeignKey("document_versions.id"), nullable=False),
        sa.Column("run_no", sa.Integer, nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("overall_result", sa.String(40), nullable=False),
        sa.Column("config_version", sa.String(32), nullable=False),
        sa.Column("checks", JSONB, nullable=False),
        sa.Column("started_at", TZ, nullable=False),
        sa.Column("completed_at", TZ, nullable=False),
        sa.Column("requested_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("created_at", TZ, nullable=False, server_default=NOW),
        sa.UniqueConstraint(
            "version_id", "run_no", name="uq_document_screening_runs_version_id_run_no"
        ),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="status"),
        sa.CheckConstraint(f"trigger IN ({TRIGGERS})", name="trigger"),
        sa.CheckConstraint(f"overall_result IN ({RESULTS})", name="overall_result"),
    )
    op.create_index("ix_document_screening_runs_case_id", "document_screening_runs", ["case_id"])
    op.create_index(
        "ix_document_screening_runs_document_id", "document_screening_runs", ["document_id"]
    )
    op.create_table(
        "document_screening_findings",
        *_common(),
        sa.Column("run_id", UUID, sa.ForeignKey("document_screening_runs.id"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("explanation", sa.Text, nullable=False),
        sa.Column("recommended_action", sa.Text, nullable=False),
        sa.Column("method", sa.String(200), nullable=False),
        sa.Column("limitations", sa.Text, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("page", sa.Integer),
        sa.Column("region", JSONB),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("tool_version", sa.String(64), nullable=False),
        sa.Column("created_at", TZ, nullable=False, server_default=NOW),
        sa.UniqueConstraint(
            "run_id", "position", name="uq_document_screening_findings_run_id_position"
        ),
        sa.CheckConstraint(f"severity IN ({SEVERITIES})", name="severity"),
    )
    op.create_index(
        "ix_document_screening_findings_case_id", "document_screening_findings", ["case_id"]
    )
    op.create_index(
        "ix_document_screening_findings_run_id", "document_screening_findings", ["run_id"]
    )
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
        op.execute(
            f"CREATE TRIGGER {table}_write_once BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
        )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop screening history. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after a backup."
        )
    for table in reversed(TABLES):
        op.drop_table(table)
