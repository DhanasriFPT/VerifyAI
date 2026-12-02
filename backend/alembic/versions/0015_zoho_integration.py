"""Zoho People integration: connection settings and sync history.

* ``integration_connections``: one row per organisation and provider. Holds the connection
  status, the OAuth refresh token **encrypted** (AES-GCM, never plain text), the Zoho accounts
  server, granted scopes and the pending OAuth ``state`` (stored as a SHA-256 hash only).
  Tenant-isolated (RLS). The app role may SELECT, INSERT and UPDATE; it can never delete a row.
* ``integration_sync_logs``: one row per connection test, import, status push or webhook
  batch (counts and an error code only - never record data or tokens). The app role may
  SELECT and INSERT, and UPDATE only the completion columns.

Additive only: no existing table is changed.

Revision ID: 0015_zoho_integration
Revises: 0014_templates_and_rules
Create Date: 2026-11-30
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0015_zoho_integration"
down_revision: str | None = "0014_templates_and_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
CONN = "integration_connections"
LOGS = "integration_sync_logs"


def _now() -> sa.TextClause:
    return sa.text("now()")


def _tenant(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")


def upgrade() -> None:
    op.create_table(
        CONN,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("credential_source", sa.String(16)),
        sa.Column("refresh_token_ciphertext", sa.LargeBinary),
        sa.Column("accounts_server", sa.String(100)),
        sa.Column("scopes", sa.String(500)),
        sa.Column("connected_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.Column("disconnected_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("disconnected_at", sa.DateTime(timezone=True)),
        sa.Column("last_tested_at", sa.DateTime(timezone=True)),
        sa.Column("last_test_ok", sa.Boolean),
        sa.Column("last_error_code", sa.String(64)),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("oauth_state_hash", sa.String(64)),
        sa.Column("oauth_state_user", UUID, sa.ForeignKey("users.id")),
        sa.Column("oauth_state_expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint("status IN ('CONNECTED', 'DISCONNECTED', 'ERROR')", name="status"),
        sa.CheckConstraint(
            "credential_source IS NULL OR credential_source IN ('OAUTH', 'ENVIRONMENT')",
            name="credential_source",
        ),
        # An OAuth connection keeps its refresh token encrypted here; an environment-token
        # connection never copies the token into the database.
        sa.CheckConstraint(
            "credential_source IS DISTINCT FROM 'ENVIRONMENT' OR refresh_token_ciphertext IS NULL",
            name="env_token_not_stored",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            name="uq_integration_connections_organization_id_provider",
        ),
    )
    op.create_index(f"ix_{CONN}_organization_id", CONN, ["organization_id"])
    _tenant(CONN)
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {CONN} TO {APP_ROLE}")

    op.create_table(
        LOGS,
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("triggered_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("summary", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error_code", sa.String(64)),
        sa.CheckConstraint("provider IN ('ZOHO_PEOPLE')", name="provider"),
        sa.CheckConstraint(
            "kind IN ('CONNECTION_TEST', 'EMPLOYEE_IMPORT', 'STATUS_PUSH', 'WEBHOOK')", name="kind"
        ),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED')", name="status"
        ),
        sa.CheckConstraint("jsonb_typeof(summary) = 'object'", name="summary_object"),
    )
    op.create_index(f"ix_{LOGS}_organization_id", LOGS, ["organization_id"])
    op.create_index(f"ix_{LOGS}_recent", LOGS, ["organization_id", "provider", "started_at"])
    _tenant(LOGS)
    op.execute(f"GRANT SELECT, INSERT ON {LOGS} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, finished_at, summary, error_code) ON {LOGS} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop the Zoho integration tables. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.drop_table(LOGS)
    op.drop_table(CONN)
