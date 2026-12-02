"""Analyst review: comments and escalations on discrepancies.

* ``discrepancy_review_notes``: append-only (SELECT and INSERT only, plus the write-once trigger
  used by the other human-review tables). ``kind`` is COMMENT (internal note) or ESCALATION
  (refer the finding to an administrator). An escalation is pending while no decision was
  recorded after it: ``resolution_version`` is the number of decisions that existed when it was
  raised. Notes are never shown to the candidate. Tenant-isolated (RLS).

Additive only.

Revision ID: 0020_discrepancy_review_notes
Revises: 0019_name_variation_code
Create Date: 2026-12-01
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0020_discrepancy_review_notes"
down_revision: str | None = "0019_name_variation_code"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "discrepancy_review_notes"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("discrepancy_id", UUID, sa.ForeignKey("discrepancies.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("resolution_version", sa.Integer, nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("kind IN ('COMMENT', 'ESCALATION')", name="kind"),
        sa.CheckConstraint("char_length(note) BETWEEN 10 AND 2000", name="note_length"),
        sa.CheckConstraint("resolution_version >= 0", name="resolution_version"),
    )
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])
    op.create_index(f"ix_{TABLE}_case_id", TABLE, ["case_id"])
    op.create_index(f"ix_{TABLE}_discrepancy_id", TABLE, ["discrepancy_id"])
    op.execute(
        f"CREATE TRIGGER {TABLE}_write_once BEFORE UPDATE OR DELETE ON {TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
    )
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the discrepancy review notes. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_table(TABLE)
