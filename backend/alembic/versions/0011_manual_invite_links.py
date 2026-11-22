"""Manually shared candidate invitation links (no email required).

Additive only:

* ``status`` gains ACTIVE (a manually shared link that can be used) and USED (the candidate
  submitted; the link is closed). ``delivery_mode`` gains MANUAL and ``delivery_status`` gains
  NOT_APPLICABLE (nothing is emailed).
* ``reusable``: a manual link may be reopened until the case is submitted, it expires or it is
  revoked (email links stay single-use, as before).
* ``used_at`` and ``revoked_by``.
* ``token_ciphertext``: the token encrypted (AES-GCM, document encryption key) so HR can copy an
  existing active link again. Lookup still uses only ``token_hash``; the ciphertext is erased when
  the link is revoked, used or expired.
* ``sent_to_email`` becomes optional (a manual link needs no email address).
* The one-live-invitation-per-case index now also covers ACTIVE.

Existing rows are unchanged.

Revision ID: 0011_manual_invite_links
Revises: 0010_staff_access
Create Date: 2026-11-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0011_manual_invite_links"
down_revision: str | None = "0010_staff_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "case_invitations"
TZ = sa.DateTime(timezone=True)
LIVE_INDEX = "uq_case_invitations_live_case"

STATUS_OLD = "'CREATED','SEND_PENDING','SENT','SEND_FAILED','EXPIRED','ACCEPTED','REVOKED'"
STATUS_NEW = STATUS_OLD + ",'ACTIVE','USED'"
DELIVERY_OLD = "'PENDING','ACCEPTED_BY_PROVIDER','CAPTURED_DEV','DELIVERED','FAILED','UNKNOWN'"
DELIVERY_NEW = DELIVERY_OLD + ",'NOT_APPLICABLE'"
MODE_OLD = "'DEVELOPMENT','PROVIDER'"
MODE_NEW = MODE_OLD + ",'MANUAL'"


def _checks(status: str, delivery: str, mode: str) -> None:
    for name in ("status", "delivery_status", "delivery_mode"):
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, type_="check")
    op.create_check_constraint("status", TABLE, f"status IN ({status})")
    op.create_check_constraint("delivery_status", TABLE, f"delivery_status IN ({delivery})")
    op.create_check_constraint(
        "delivery_mode", TABLE, f"delivery_mode IS NULL OR delivery_mode IN ({mode})"
    )


def _live_index(statuses: str) -> None:
    op.drop_index(LIVE_INDEX, table_name=TABLE)
    op.create_index(
        LIVE_INDEX, TABLE, ["case_id"], unique=True,
        postgresql_where=sa.text(f"status IN ({statuses})"),
    )  # fmt: skip


def upgrade() -> None:
    op.add_column(
        TABLE, sa.Column("reusable", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(TABLE, sa.Column("used_at", TZ))
    op.add_column(TABLE, sa.Column("revoked_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id")))
    op.add_column(TABLE, sa.Column("token_ciphertext", sa.LargeBinary()))
    op.alter_column(TABLE, "sent_to_email", nullable=True)
    _checks(STATUS_NEW, DELIVERY_NEW, MODE_NEW)
    _live_index("'CREATED','SEND_PENDING','SENT','ACTIVE'")
    # A stored token copy only makes sense for a usable manual link.
    op.create_check_constraint(
        "token_ciphertext_live", TABLE, "token_ciphertext IS NULL OR status = 'ACTIVE'"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(f"ck_{TABLE}_token_ciphertext_live"), TABLE, type_="check")
    # Manual links cannot be represented by the older schema: close them first.
    op.execute(
        "UPDATE case_invitations SET status = 'REVOKED', revoked_at = coalesce(revoked_at, now()), "
        "revoked_reason = coalesce(revoked_reason, 'downgrade') WHERE status IN ('ACTIVE','USED')"
    )
    op.execute(
        "UPDATE case_invitations SET delivery_status = 'UNKNOWN' WHERE delivery_status = 'NOT_APPLICABLE'"
    )
    op.execute("UPDATE case_invitations SET delivery_mode = NULL WHERE delivery_mode = 'MANUAL'")
    op.execute("UPDATE case_invitations SET sent_to_email = '' WHERE sent_to_email IS NULL")
    _live_index("'CREATED','SEND_PENDING','SENT'")
    _checks(STATUS_OLD, DELIVERY_OLD, MODE_OLD)
    op.alter_column(TABLE, "sent_to_email", nullable=False)
    for col in ("token_ciphertext", "revoked_by", "used_at", "reusable"):
        op.drop_column(TABLE, col)
