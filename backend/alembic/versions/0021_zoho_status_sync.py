"""Zoho People status sync (Milestone 10).

* ``integration_status_mappings``: versioned mapping of the synced BGV status values to Zoho
  field label names (a change is a new row). Tenant-isolated (RLS); the app role may SELECT
  and INSERT only.
* ``integration_status_pushes``: one row per attempt to send a case's status to Zoho People,
  holding only the synced values (case ID, statuses, completed date) and the outcome.
  Append-only: RLS, SELECT and INSERT for the app role, and the write-once trigger.

Additive only: no existing table, column or row is changed.

Revision ID: 0021_zoho_status_sync
Revises: 0020_discrepancy_review_notes
Create Date: 2026-12-01
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0021_zoho_status_sync"
down_revision: str | None = "0020_discrepancy_review_notes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
MAPPINGS = "integration_status_mappings"
PUSHES = "integration_status_pushes"


def _tenant_table(table: str) -> None:
    op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")


def _created_at() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def upgrade() -> None:
    op.create_table(
        MAPPINGS,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("form_name", sa.String(64), nullable=False),
        sa.Column("fields", pg.JSONB, nullable=False),
        sa.Column("date_format", sa.String(32), nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        _created_at(),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("version_no >= 1", name="version_no"),
        sa.CheckConstraint("jsonb_typeof(fields) = 'object'", name="fields_object"),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "version_no",
            name="uq_integration_status_mappings_org_provider_version",
        ),
    )
    _tenant_table(MAPPINGS)

    op.create_table(
        PUSHES,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_employee_id", sa.String(100), nullable=False),
        sa.Column("external_record_id", sa.String(64)),
        sa.Column("mapping_version", sa.Integer, nullable=False),
        sa.Column("values", pg.JSONB, nullable=False),
        sa.Column("values_sha256", sa.String(64), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("zoho_code", sa.Integer),
        sa.Column("sync_log_id", UUID, sa.ForeignKey("integration_sync_logs.id")),
        sa.Column("triggered_by", UUID, sa.ForeignKey("users.id")),
        _created_at(),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("result IN ('SENT', 'FAILED')", name="result"),
        sa.CheckConstraint("jsonb_typeof(\"values\") = 'object'", name="values_object"),
        sa.CheckConstraint("mapping_version >= 1", name="mapping_version"),
    )
    _tenant_table(PUSHES)
    op.create_index(f"ix_{PUSHES}_case_created", PUSHES, ["case_id", "created_at"])
    op.execute(
        f"CREATE TRIGGER {PUSHES}_write_once BEFORE UPDATE OR DELETE ON {PUSHES} "
        "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the Zoho status sync history. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_table(PUSHES)
    op.drop_table(MAPPINGS)
