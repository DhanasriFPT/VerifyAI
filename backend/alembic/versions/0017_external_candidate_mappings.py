"""Zoho People import, Milestone 3: link Zoho employees to VerifyAI candidates.

* ``external_candidate_mappings``: one row per (organisation, provider, external employee ID)
  and at most one external employee per candidate - the duplicate guard for imports.
  Tenant-isolated (RLS). The app role may SELECT and INSERT, and UPDATE only the sync
  bookkeeping columns; it cannot change which employee a candidate is linked to, and cannot
  delete links.

Additive only.

Revision ID: 0017_external_candidate_mappings
Revises: 0016_zoho_field_mapping
Create Date: 2026-11-30
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0017_external_candidate_mappings"
down_revision: str | None = "0016_zoho_field_mapping"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "external_candidate_mappings"
UPDATABLE = (
    "external_record_id",
    "last_result",
    "last_synced_at",
    "last_synced_by",
    "mapping_version",
    "updated_at",
)


def upgrade() -> None:
    now = sa.text("now()")
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_employee_id", sa.String(100), nullable=False),
        sa.Column("external_record_id", sa.String(64)),
        sa.Column("link_method", sa.String(24), nullable=False),
        sa.Column("last_result", sa.String(16), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_synced_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("mapping_version", sa.Integer),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("link_method IN ('CREATED', 'LINKED_BY_EMAIL')", name="link_method"),
        sa.CheckConstraint(
            "last_result IN ('CREATED', 'LINKED', 'UPDATED', 'UNCHANGED')", name="last_result"
        ),
        sa.CheckConstraint("length(btrim(external_employee_id)) > 0", name="external_id"),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "external_employee_id",
            name="uq_external_candidate_mappings_org_provider_external_id",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "candidate_id",
            name="uq_external_candidate_mappings_org_provider_candidate",
        ),
    )
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])
    op.create_index(f"ix_{TABLE}_candidate_id", TABLE, ["candidate_id"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE ({', '.join(UPDATABLE)}) ON {TABLE} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the Zoho candidate links. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_table(TABLE)
