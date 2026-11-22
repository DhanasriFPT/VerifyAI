"""Milestone 7: case assistant interactions.

Additive only. Tenant-scoped (RLS), insert-only for the application role, write-once by trigger.
An ANSWERED interaction must cite at least one piece of evidence (CHECK).

Revision ID: 0008_case_assistant
Revises: 0007_human_review_and_report
Create Date: 2026-11-19
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0008_case_assistant"
down_revision: str | None = "0007_human_review_and_report"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLE = "assistant_interactions"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("intent", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("answer", pg.JSONB, nullable=False),
        sa.Column("retrieved_ids", pg.JSONB, nullable=False),
        sa.Column("cited_ids", pg.JSONB, nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("input_sha256", sa.String(64)),
        sa.Column("dropped_claims", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("fallback_reason", sa.String(64)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("status IN ('ANSWERED', 'NO_EVIDENCE', 'REFUSED')", name="status"),
        sa.CheckConstraint("char_length(question) BETWEEN 3 AND 500", name="question_length"),
        sa.CheckConstraint(
            "status <> 'ANSWERED' OR jsonb_array_length(cited_ids) >= 1", name="answer_cites"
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
    op.execute(
        f"CREATE TRIGGER {TABLE}_write_once BEFORE UPDATE OR DELETE ON {TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop assistant history. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only "
            "on a disposable database after a backup."
        )
    op.drop_table(TABLE)
