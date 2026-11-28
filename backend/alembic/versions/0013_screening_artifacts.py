"""Screening artifacts: generated visuals (region overlays, error-level heatmaps).

Adds ``document_screening_artifacts``. The image bytes are stored encrypted in the document
storage (never a public URL); this table records where, with a SHA-256. Tenant-isolated with
row-level security; the app role may only SELECT and INSERT and the write-once trigger blocks
UPDATE and DELETE. Additive only.

Revision ID: 0013_screening_artifacts
Revises: 0012_document_screening
Create Date: 2026-11-25
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0013_screening_artifacts"
down_revision: str | None = "0012_document_screening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "document_screening_artifacts"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("run_id", UUID, sa.ForeignKey("document_screening_runs.id"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False, unique=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("kind IN ('REGION_OVERLAY', 'ELA_HEATMAP')", name="kind"),
        sa.CheckConstraint("content_type IN ('image/png')", name="content_type"),
        sa.UniqueConstraint("run_id", "name", name="uq_document_screening_artifacts_run_id_name"),
    )
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])
    op.create_index(f"ix_{TABLE}_run_id", TABLE, ["run_id"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")
    op.execute(
        f"CREATE TRIGGER {TABLE}_write_once BEFORE UPDATE OR DELETE ON {TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop screening artifacts. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after a backup."
        )
    op.drop_table(TABLE)
