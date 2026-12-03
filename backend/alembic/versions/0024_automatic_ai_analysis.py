"""Automatic AI analysis: runs started by the system, and early results.

Additive only: existing rows keep their values (``provisional`` defaults to false).

Revision ID: 0024_automatic_ai_analysis
Revises: 0023_ai_agents
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_automatic_ai_analysis"
down_revision: str | None = "0023_ai_agents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "ai_agent_runs"


def upgrade() -> None:
    op.add_column(
        TABLE, sa.Column("provisional", sa.Boolean, nullable=False, server_default=sa.text("false"))
    )
    op.alter_column(TABLE, "triggered_by", nullable=True)
    op.drop_constraint(op.f("ck_ai_agent_runs_trigger"), TABLE, type_="check")
    op.create_check_constraint(
        op.f("ck_ai_agent_runs_trigger"), TABLE, "trigger IN ('RUN', 'RETRY', 'AUTO')"
    )
    op.create_check_constraint(
        op.f("ck_ai_agent_runs_started_by"), TABLE, "(trigger = 'AUTO') = (triggered_by IS NULL)"
    )


def downgrade() -> None:
    raise RuntimeError("Not reversible: automatic runs are write-once records.")
