"""Candidate portal: the candidate reviews the details HR holds about them.

* ``candidate_record_reviews``: append-only. Each row is the candidate's answer for one case:
  the details are correct, or a short note saying what is wrong. The latest row counts; earlier
  rows are kept. Tenant-isolated (RLS); the app role may SELECT and INSERT only.

Additive only.

Revision ID: 0018_candidate_record_reviews
Revises: 0017_external_candidate_mappings
Create Date: 2026-11-30
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0018_candidate_record_reviews"
down_revision: str | None = "0017_external_candidate_mappings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "candidate_record_reviews"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("confirmed", sa.Boolean, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("note IS NULL OR length(note) <= 1000", name="note_length"),
        # A correction request must say what is wrong.
        sa.CheckConstraint(
            "confirmed OR length(btrim(coalesce(note, ''))) > 0", name="correction_has_note"
        ),
    )
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])
    op.create_index(f"ix_{TABLE}_case_id", TABLE, ["case_id"])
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
            "Refusing to drop the candidate record reviews. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_table(TABLE)
