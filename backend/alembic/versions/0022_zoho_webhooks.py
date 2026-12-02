"""Zoho People webhooks (Milestone 11).

* ``integration_webhook_keys``: the secret Zoho sends in a custom header, stored only as a
  SHA-256 digest. One active key per organisation; rotating revokes the old one. The app role
  may SELECT and INSERT, and UPDATE only ``revoked_at``, ``revoked_by`` and ``last_used_at``.
* ``zoho_webhook_lookup(digest)``: a narrow SECURITY DEFINER lookup from the secret's digest to
  its organisation, needed before any tenant context exists (same pattern as the candidate
  invitation lookup).
* ``integration_webhook_events``: one row per webhook request that passed authentication,
  holding the idempotency key, the event type, the Zoho employee ID and the result - never the
  request body. Append-only: RLS, SELECT and INSERT, and the write-once trigger.

Additive only: no existing table, column or row is changed.

Revision ID: 0022_zoho_webhooks
Revises: 0021_zoho_status_sync
Create Date: 2026-12-01
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0022_zoho_webhooks"
down_revision: str | None = "0021_zoho_status_sync"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
KEYS = "integration_webhook_keys"
EVENTS = "integration_webhook_events"
RESULTS = ("CREATED", "UPDATED", "UNCHANGED", "SKIPPED", "NOT_FOUND", "DUPLICATE", "FAILED")


def _now() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def _tenant(table: str) -> None:
    op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")


def upgrade() -> None:
    op.create_table(
        KEYS,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("token_hash", pg.BYTEA, nullable=False),
        sa.Column("token_hint", sa.String(8), nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        _now(),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        sa.UniqueConstraint("token_hash", name="uq_integration_webhook_keys_token_hash"),
    )
    _tenant(KEYS)
    op.execute(f"GRANT UPDATE (revoked_at, revoked_by, last_used_at) ON {KEYS} TO {APP_ROLE}")
    op.create_index(
        "uq_integration_webhook_keys_active",
        KEYS,
        ["organization_id", "provider"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.execute(
        """
        CREATE FUNCTION zoho_webhook_lookup(p_digest bytea)
        RETURNS TABLE (key_id uuid, organization_id uuid, revoked_at timestamptz,
                       org_status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT k.id, k.organization_id, k.revoked_at, o.status::text
            FROM integration_webhook_keys k JOIN organizations o ON o.id = k.organization_id
            WHERE k.token_hash = p_digest AND k.provider = 'ZOHO_PEOPLE'
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION zoho_webhook_lookup(bytea) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION zoho_webhook_lookup(bytea) TO {APP_ROLE}")

    results = ", ".join(f"'{r}'" for r in RESULTS)
    op.create_table(
        EVENTS,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("webhook_key_id", UUID, sa.ForeignKey(f"{KEYS}.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("key_kind", sa.String(16), nullable=False),
        sa.Column("event_type", sa.String(64)),
        sa.Column("external_employee_id", sa.String(100)),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id")),
        sa.Column("duplicate_of", UUID, sa.ForeignKey(f"{EVENTS}.id")),
        sa.Column("error_code", sa.String(64)),
        sa.Column("zoho_code", sa.Integer),
        sa.Column("sync_log_id", UUID, sa.ForeignKey("integration_sync_logs.id")),
        _now(),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("key_kind IN ('EVENT_ID', 'PAYLOAD')", name="key_kind"),
        sa.CheckConstraint(f"result IN ({results})", name="result"),
    )
    _tenant(EVENTS)
    op.create_index(
        f"ix_{EVENTS}_org_key_created", EVENTS, ["organization_id", "idempotency_key", "created_at"]
    )
    op.execute(
        f"CREATE TRIGGER {EVENTS}_write_once BEFORE UPDATE OR DELETE ON {EVENTS} "
        "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the Zoho webhook keys and event history. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_table(EVENTS)
    op.execute("DROP FUNCTION IF EXISTS zoho_webhook_lookup(bytea)")
    op.drop_table(KEYS)
