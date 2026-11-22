"""Organization self-registration, staff invitations and password reset.

Additive only; no existing table or row is removed.

* ``organizations.domain``: the company domain captured at self-registration (unique, lowercase).
  Existing organizations keep NULL.
* ``users.status`` may now also be ``INVITED`` (account created by an administrator, waiting for
  the invitee to set a password). Existing rows are unchanged.
* ``user_action_tokens``: single-use, expiring tokens for staff invitations and password resets.
  Only the SHA-256 digest of a token is stored. Tenant-isolated with RLS like the other tables.
* Two narrow SECURITY DEFINER functions for the only pre-tenant steps:
  ``auth_register_organization`` (create the organization row) and
  ``auth_lookup_action_token`` (resolve a token digest to its tenant).

Revision ID: 0010_staff_access
Revises: 0009_invitation_delivery
Create Date: 2026-11-19
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0010_staff_access"
down_revision: str | None = "0009_invitation_delivery"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TZ = sa.DateTime(timezone=True)

REGISTER_FN = "auth_register_organization(text, text, text)"
LOOKUP_FN = "auth_lookup_action_token(bytea)"


def upgrade() -> None:
    # --- organizations.domain -------------------------------------------------------------
    op.add_column("organizations", sa.Column("domain", sa.String(253)))
    op.create_check_constraint(
        "domain_lowercase", "organizations", "domain IS NULL OR domain = lower(domain)"
    )
    op.create_index(
        "uq_organizations_domain",
        "organizations",
        ["domain"],
        unique=True,
        postgresql_where=sa.text("domain IS NOT NULL"),
    )

    # --- users.status gains INVITED -------------------------------------------------------
    op.drop_constraint(op.f("ck_users_status"), "users", type_="check")
    op.create_check_constraint("status", "users", "status IN ('ACTIVE','DISABLED','INVITED')")

    # --- user_action_tokens -----------------------------------------------------------------
    op.create_table(
        "user_action_tokens",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("purpose", sa.String(24), nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("created_at", TZ, nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", UUID),
        sa.Column("expires_at", TZ, nullable=False),
        sa.Column("consumed_at", TZ),
        sa.Column("revoked_at", TZ),
        sa.Column("revoked_reason", sa.String(32)),
        sa.Column("requested_ip", sa.String(64)),
        sa.CheckConstraint("purpose IN ('INVITATION','PASSWORD_RESET')", name="purpose"),
        sa.UniqueConstraint("token_hash", name="uq_user_action_tokens_token_hash"),
    )
    op.create_index(
        "ix_user_action_tokens_organization_id", "user_action_tokens", ["organization_id"]
    )
    op.create_index("ix_user_action_tokens_user_id", "user_action_tokens", ["user_id"])
    op.execute("ALTER TABLE user_action_tokens ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON user_action_tokens TO {APP_ROLE} "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute("REVOKE ALL ON user_action_tokens FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON user_action_tokens TO {APP_ROLE}")

    # --- pre-tenant functions ---------------------------------------------------------------
    # Creates only the organization row. Everything else (admin user, role, audit) is written by
    # the application under the new organization's RLS context.
    op.execute(
        """
        CREATE FUNCTION auth_register_organization(p_name text, p_slug text, p_domain text)
        RETURNS uuid
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            v_id uuid;
        BEGIN
            INSERT INTO organizations (name, slug, domain, status)
            VALUES (p_name, p_slug, lower(p_domain), 'ACTIVE')
            RETURNING id INTO v_id;
            RETURN v_id;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION auth_lookup_action_token(p_digest bytea)
        RETURNS TABLE (token_id uuid, organization_id uuid, user_id uuid, purpose text,
                       expires_at timestamptz, consumed_at timestamptz, revoked_at timestamptz,
                       user_status text, org_status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT t.id, t.organization_id, t.user_id, t.purpose::text, t.expires_at,
                   t.consumed_at, t.revoked_at, u.status::text, o.status::text
            FROM user_action_tokens t
            JOIN users u ON u.id = t.user_id
            JOIN organizations o ON o.id = t.organization_id
            WHERE t.token_hash = p_digest
        $$
        """
    )
    for fn in (REGISTER_FN, LOOKUP_FN):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {APP_ROLE}")


def downgrade() -> None:
    """Drops only what this revision added. Refuses while INVITED users exist (their status
    would violate the restored constraint); resolve those accounts first."""
    op.execute(f"DROP FUNCTION IF EXISTS {LOOKUP_FN}")
    op.execute(f"DROP FUNCTION IF EXISTS {REGISTER_FN}")
    op.drop_table("user_action_tokens")
    op.drop_constraint(op.f("ck_users_status"), "users", type_="check")
    op.create_check_constraint("status", "users", "status IN ('ACTIVE','DISABLED')")
    op.drop_index("uq_organizations_domain", "organizations")
    op.drop_constraint(op.f("ck_organizations_domain_lowercase"), "organizations", type_="check")
    op.drop_column("organizations", "domain")
