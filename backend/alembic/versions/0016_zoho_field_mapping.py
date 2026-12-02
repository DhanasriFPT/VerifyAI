"""Zoho People employee import: configurable field mapping and preview history.

* ``integration_field_mappings``: versioned mapping from Zoho field names to VerifyAI candidate
  fields (a change is a new row; earlier versions are kept for audit). Tenant-isolated (RLS);
  the app role may SELECT and INSERT only.
* ``integration_sync_logs.kind`` also allows ``EMPLOYEE_PREVIEW`` (counts only - previewed
  employee data is never stored).

Additive only.

Revision ID: 0016_zoho_field_mapping
Revises: 0015_zoho_integration
Create Date: 2026-11-30
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0016_zoho_field_mapping"
down_revision: str | None = "0015_zoho_integration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "integration_field_mappings"
KINDS_OLD = "'CONNECTION_TEST', 'EMPLOYEE_IMPORT', 'STATUS_PUSH', 'WEBHOOK'"
KINDS_NEW = KINDS_OLD + ", 'EMPLOYEE_PREVIEW'"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("form_name", sa.String(64), nullable=False),
        sa.Column("fields", pg.JSONB, nullable=False),
        sa.Column("date_format", sa.String(32), nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("version_no >= 1", name="version_no"),
        sa.CheckConstraint("jsonb_typeof(fields) = 'object'", name="fields_object"),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "version_no",
            name="uq_integration_field_mappings_org_provider_version",
        ),
    )
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")

    op.drop_constraint("ck_integration_sync_logs_kind", "integration_sync_logs")
    op.create_check_constraint("kind", "integration_sync_logs", f"kind IN ({KINDS_NEW})")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the Zoho field mappings. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.execute("DELETE FROM integration_sync_logs WHERE kind = 'EMPLOYEE_PREVIEW'")
    op.drop_constraint("ck_integration_sync_logs_kind", "integration_sync_logs")
    op.create_check_constraint("kind", "integration_sync_logs", f"kind IN ({KINDS_OLD})")
    op.drop_table(TABLE)
