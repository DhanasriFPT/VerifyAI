"""Reference templates, template-comparison visuals and cross-document rule assessments.

* ``reference_templates``: internal reference templates, versioned (a new version is a new
  row). Tenant-isolated (RLS). The app role may SELECT and INSERT, and UPDATE only the
  retirement columns (column-level grant); it can never delete a template.
* ``document_screening_artifacts.kind`` also allows ``TEMPLATE_OVERLAY``.
* ``discrepancies`` gains ``severity``, ``recommended_action`` and ``details`` (deterministic
  assessment). Nullable: findings of earlier runs are left exactly as they were.

Additive only.

Revision ID: 0014_templates_and_rules
Revises: 0013_screening_artifacts
Create Date: 2026-11-25
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0014_templates_and_rules"
down_revision: str | None = "0013_screening_artifacts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "reference_templates"
SOURCES = (
    "SYNTHETIC_DEMO",
    "ORGANIZATION_SUPPLIED",
    "ISSUER_SUPPLIED_WITH_PERMISSION",
    "INTERNAL_APPROVED_SAMPLE",
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("template_key", UUID, nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("document_type", sa.String(32), nullable=False),
        sa.Column("issuer_name", sa.String(160)),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("source_note", sa.Text),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("image_storage_key", sa.String(512), nullable=False, unique=True),
        sa.Column("image_sha256", sa.String(64), nullable=False),
        sa.Column("sample_sha256", sa.String(64), nullable=False),
        sa.Column("sample_content_type", sa.String(32), nullable=False),
        sa.Column("image_width", sa.Integer, nullable=False),
        sa.Column("image_height", sa.Integer, nullable=False),
        sa.Column("regions", pg.JSONB, nullable=False),
        sa.Column("expected_labels", pg.JSONB, nullable=False),
        sa.Column("label_positions", pg.JSONB, nullable=False),
        sa.Column("fonts", pg.JSONB, nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.Column("retired_by", UUID, sa.ForeignKey("users.id")),
        sa.CheckConstraint(
            "source IN (" + ", ".join(f"'{s}'" for s in SOURCES) + ")", name="source"
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("version_no >= 1", name="version_no"),
        sa.CheckConstraint("jsonb_typeof(regions) = 'array'", name="regions_array"),
        sa.UniqueConstraint(
            "organization_id",
            "template_key",
            "version_no",
            name="uq_reference_templates_organization_id_template_key_version_no",
        ),
    )
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])
    op.create_index(f"ix_{TABLE}_lookup", TABLE, ["organization_id", "document_type", "status"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, retired_at, retired_by) ON {TABLE} TO {APP_ROLE}")

    op.drop_constraint("ck_document_screening_artifacts_kind", "document_screening_artifacts")
    op.create_check_constraint(
        "kind",
        "document_screening_artifacts",
        "kind IN ('REGION_OVERLAY', 'ELA_HEATMAP', 'TEMPLATE_OVERLAY')",
    )

    op.add_column("discrepancies", sa.Column("severity", sa.String(16)))
    op.add_column("discrepancies", sa.Column("recommended_action", sa.String(40)))
    op.add_column("discrepancies", sa.Column("details", pg.JSONB))
    op.create_check_constraint(
        "severity",
        "discrepancies",
        "severity IS NULL OR severity IN ('INFORMATIONAL', 'LOW', 'MEDIUM', 'HIGH')",
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop reference templates and rule assessments. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_constraint("ck_discrepancies_severity", "discrepancies")
    for col in ("details", "recommended_action", "severity"):
        op.drop_column("discrepancies", col)
    op.drop_constraint("ck_document_screening_artifacts_kind", "document_screening_artifacts")
    op.create_check_constraint(
        "kind", "document_screening_artifacts", "kind IN ('REGION_OVERLAY', 'ELA_HEATMAP')"
    )
    op.drop_table(TABLE)
