"""Invitation delivery tracking.

Additive only. Adds lifecycle status, delivery status/mode, provider message id, failure code,
sent/opened timestamps and the candidate id to ``case_invitations``. Existing rows are backfilled:
their delivery was never tracked, so ``delivery_status`` is ``UNKNOWN`` (not "delivered").
A partial unique index allows at most one live (CREATED / SEND_PENDING / SENT) invitation per case.

Revision ID: 0009_invitation_delivery
Revises: 0008_case_assistant
Create Date: 2026-11-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0009_invitation_delivery"
down_revision: str | None = "0008_case_assistant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "case_invitations"
UUID = pg.UUID(as_uuid=True)
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id")))
    op.add_column(TABLE, sa.Column("status", sa.String(16)))
    op.add_column(TABLE, sa.Column("delivery_status", sa.String(24)))
    op.add_column(TABLE, sa.Column("delivery_mode", sa.String(16)))
    op.add_column(TABLE, sa.Column("provider", sa.String(32)))
    op.add_column(TABLE, sa.Column("provider_message_id", sa.String(256)))
    op.add_column(TABLE, sa.Column("failure_code", sa.String(64)))
    op.add_column(TABLE, sa.Column("sent_at", TZ))
    op.add_column(TABLE, sa.Column("opened_at", TZ))

    # Backfill (runs as the migrator, which owns the table and is not subject to RLS).
    op.execute(
        """
        UPDATE case_invitations i SET
            candidate_id = c.candidate_id,
            status = CASE
                WHEN i.accepted_at IS NOT NULL THEN 'ACCEPTED'
                WHEN i.revoked_at IS NOT NULL THEN 'REVOKED'
                ELSE 'SENT' END,
            delivery_status = 'UNKNOWN',
            sent_at = i.created_at
        FROM bgv_cases c WHERE c.id = i.case_id
        """
    )
    # Defensive: if a case somehow has several open links, keep only the newest one live.
    op.execute(
        """
        UPDATE case_invitations i SET status = 'REVOKED', revoked_at = now(), revoked_reason = 'superseded'
        WHERE i.status = 'SENT' AND EXISTS (
            SELECT 1 FROM case_invitations n WHERE n.case_id = i.case_id AND n.status = 'SENT'
              AND (n.created_at, n.id) > (i.created_at, i.id))
        """
    )
    op.alter_column(TABLE, "candidate_id", nullable=False)
    op.alter_column(TABLE, "status", nullable=False)
    op.alter_column(TABLE, "delivery_status", nullable=False)
    op.create_check_constraint(
        "status",
        TABLE,
        "status IN ('CREATED','SEND_PENDING','SENT','SEND_FAILED','EXPIRED','ACCEPTED','REVOKED')",
    )
    op.create_check_constraint(
        "delivery_status",
        TABLE,
        "delivery_status IN ('PENDING','ACCEPTED_BY_PROVIDER','CAPTURED_DEV','DELIVERED',"
        "'FAILED','UNKNOWN')",
    )
    op.create_check_constraint(
        "delivery_mode",
        TABLE,
        "delivery_mode IS NULL OR delivery_mode IN ('DEVELOPMENT','PROVIDER')",
    )
    op.create_index(
        "uq_case_invitations_live_case",
        TABLE,
        ["case_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('CREATED','SEND_PENDING','SENT')"),
    )


def downgrade() -> None:
    # Dropping only the added tracking columns (the invitations themselves are kept).
    op.drop_index("uq_case_invitations_live_case", TABLE)
    for name in ("delivery_mode", "delivery_status", "status"):
        op.drop_constraint(f"ck_{TABLE}_{name}", TABLE, type_="check")
    for col in (
        "opened_at", "sent_at", "failure_code", "provider_message_id", "provider",
        "delivery_mode", "delivery_status", "status", "candidate_id",
    ):  # fmt: skip
        op.drop_column(TABLE, col)
