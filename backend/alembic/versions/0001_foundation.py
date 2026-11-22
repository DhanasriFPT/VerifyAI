"""Milestone 1 foundation: tenants, identity, sessions, RLS and append-only audit log.

Revision ID: 0001_foundation
Revises:
Create Date: 2026-11-18
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0001_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")

UUID = pg.UUID(as_uuid=True)
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")


def _ts(name: str, nullable: bool = False, default: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=nullable, server_default=NOW if default else None
    )


def upgrade() -> None:
    # --- tables ---------------------------------------------------------------------------
    op.create_table(
        "organizations",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint("status IN ('ACTIVE','SUSPENDED')", name="status"),
        sa.UniqueConstraint("slug", name="uq_organizations_slug"),
    )

    op.create_table(
        "roles",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.UniqueConstraint("code", name="uq_roles_code"),
    )

    op.create_table(
        "users",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.Text, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("failed_login_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", UUID),
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint("status IN ('ACTIVE','DISABLED')", name="status"),
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_organization_id", "users", ["organization_id"])

    op.create_table(
        "user_roles",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role_id", UUID, sa.ForeignKey("roles.id"), nullable=False),
        _ts("created_at"),
        sa.Column("created_by", UUID),
        sa.UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_id_role_id"),
    )
    op.create_index("ix_user_roles_organization_id", "user_roles", ["organization_id"])
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])

    op.create_table(
        "auth_sessions",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("csrf_token_hash", sa.LargeBinary, nullable=False),
        _ts("created_at"),
        _ts("last_seen_at"),
        _ts("expires_at", default=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.String(32)),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("user_agent", sa.String(256)),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index("ix_auth_sessions_organization_id", "auth_sessions", ["organization_id"])
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("organization_id", UUID),  # NULL = platform/system chain (e.g. unknown login)
        sa.Column("seq", sa.BigInteger, nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", UUID),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(64)),
        sa.Column("entity_id", sa.String(64)),
        sa.Column("case_id", UUID),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("request_id", sa.String(64)),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("details", pg.JSONB, nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("row_hash", sa.String(64), nullable=False),
        sa.CheckConstraint("actor_type IN ('USER','CANDIDATE','SYSTEM','AI')", name="actor_type"),
        sa.CheckConstraint("outcome IN ('SUCCESS','FAILURE','DENIED')", name="outcome"),
    )
    op.create_index("ix_audit_logs_organization_id_seq", "audit_logs", ["organization_id", "seq"])
    op.execute(
        "CREATE UNIQUE INDEX uq_audit_logs_chain_seq ON audit_logs "
        "((coalesce(organization_id, '00000000-0000-0000-0000-000000000000'::uuid)), seq)"
    )

    # --- reference data -------------------------------------------------------------------
    op.execute(
        """
        INSERT INTO roles (code, name, description) VALUES
        ('ADMIN', 'Administrator', 'Users, roles, configuration, model registry and audit viewer.'),
        ('HR_RECRUITER', 'HR / Recruiter', 'Create candidates and preliminary cases, invite candidates, track progress, view approved preliminary reports.'),
        ('BGV_ANALYST', 'BGV Analyst', 'Review extraction, evidence and discrepancies; request clarification; approve preliminary reports.'),
        ('CANDIDATE', 'Candidate', 'Consent, submit information and documents, respond to clarifications.'),
        ('AUDITOR', 'Auditor', 'Read approved case evidence and immutable access/AI activity history.')
        """
    )

    # --- tenant isolation (row-level security) --------------------------------------------
    op.execute(
        """
        CREATE FUNCTION app_current_org() RETURNS uuid
        LANGUAGE sql STABLE
        AS $$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$
        """
    )
    op.execute("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON organizations TO {APP_ROLE} "
        "USING (id = app_current_org()) WITH CHECK (id = app_current_org())"
    )
    for table in ("users", "user_roles", "auth_sessions"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_read ON audit_logs FOR SELECT TO {APP_ROLE} "
        "USING (organization_id = app_current_org())"
    )

    # --- pre-tenant lookups (narrow SECURITY DEFINER functions) ----------------------------
    op.execute(
        """
        CREATE FUNCTION auth_lookup_user(p_email text)
        RETURNS TABLE (id uuid, organization_id uuid, password_hash text, status text,
                       locked_until timestamptz, org_status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT u.id, u.organization_id, u.password_hash, u.status::text, u.locked_until,
                   o.status::text
            FROM users u JOIN organizations o ON o.id = u.organization_id
            WHERE u.email = lower(p_email)
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION auth_lookup_session(p_digest bytea)
        RETURNS TABLE (session_id uuid, user_id uuid, organization_id uuid, csrf_token_hash bytea,
                       last_seen_at timestamptz, expires_at timestamptz, revoked_at timestamptz,
                       user_status text, org_status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT s.id, s.user_id, s.organization_id, s.csrf_token_hash, s.last_seen_at,
                   s.expires_at, s.revoked_at, u.status::text, o.status::text
            FROM auth_sessions s
            JOIN users u ON u.id = s.user_id
            JOIN organizations o ON o.id = s.organization_id
            WHERE s.token_hash = p_digest
        $$
        """
    )

    # --- append-only, hash-chained audit log ----------------------------------------------
    op.execute(
        """
        CREATE FUNCTION audit_row_hash(
            p_id uuid, p_org uuid, p_seq bigint, p_ts timestamptz, p_actor_type text,
            p_actor_id uuid, p_action text, p_entity_type text, p_entity_id text, p_case_id uuid,
            p_outcome text, p_request_id text, p_ip text, p_details jsonb, p_prev text)
        RETURNS text
        LANGUAGE sql STABLE SET search_path = public, pg_temp
        AS $$
            SELECT encode(sha256(convert_to(jsonb_build_array(
                p_id, p_org, p_seq, floor(extract(epoch FROM p_ts) * 1000000)::bigint,
                p_actor_type, p_actor_id, p_action, p_entity_type, p_entity_id, p_case_id,
                p_outcome, p_request_id, p_ip, p_details, p_prev)::text, 'UTF8')), 'hex')
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION append_audit_log(
            p_org uuid, p_actor_type text, p_actor_id uuid, p_action text, p_entity_type text,
            p_entity_id text, p_case_id uuid, p_outcome text, p_request_id text, p_ip text,
            p_details jsonb)
        RETURNS uuid
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            v_zero CONSTANT uuid := '00000000-0000-0000-0000-000000000000';
            v_id uuid := gen_random_uuid();
            v_ts timestamptz := clock_timestamp();
            v_details jsonb := coalesce(p_details, '{}'::jsonb);
            v_seq bigint;
            v_prev text;
        BEGIN
            IF p_org IS NOT NULL AND p_org IS DISTINCT FROM app_current_org() THEN
                RAISE EXCEPTION 'audit organization does not match tenant context'
                    USING ERRCODE = '42501';
            END IF;
            -- Serialise appends per chain so seq/prev_hash are gap-free and ordered.
            PERFORM pg_advisory_xact_lock(
                hashtextextended('verifyai.audit:' || coalesce(p_org, v_zero)::text, 0));
            SELECT a.seq, a.row_hash INTO v_seq, v_prev
              FROM audit_logs a
             WHERE coalesce(a.organization_id, v_zero) = coalesce(p_org, v_zero)
             ORDER BY a.seq DESC LIMIT 1;
            v_seq := coalesce(v_seq, 0) + 1;
            v_prev := coalesce(v_prev, repeat('0', 64));
            INSERT INTO audit_logs (id, organization_id, seq, occurred_at, actor_type, actor_id,
                action, entity_type, entity_id, case_id, outcome, request_id, ip_address, details,
                prev_hash, row_hash)
            VALUES (v_id, p_org, v_seq, v_ts, p_actor_type, p_actor_id, p_action, p_entity_type,
                p_entity_id, p_case_id, p_outcome, p_request_id, p_ip, v_details, v_prev,
                audit_row_hash(v_id, p_org, v_seq, v_ts, p_actor_type, p_actor_id, p_action,
                    p_entity_type, p_entity_id, p_case_id, p_outcome, p_request_id, p_ip,
                    v_details, v_prev));
            RETURN v_id;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION verify_audit_chain()
        RETURNS TABLE (checked bigint, first_broken_seq bigint)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            v_org uuid := app_current_org();
            v_prev text := repeat('0', 64);
            v_expected bigint := 1;
            r record;
        BEGIN
            IF v_org IS NULL THEN
                RAISE EXCEPTION 'tenant context required' USING ERRCODE = '42501';
            END IF;
            checked := 0;
            FOR r IN SELECT * FROM audit_logs a WHERE a.organization_id = v_org ORDER BY a.seq LOOP
                checked := checked + 1;
                IF r.seq <> v_expected OR r.prev_hash <> v_prev OR r.row_hash <> audit_row_hash(
                        r.id, r.organization_id, r.seq, r.occurred_at, r.actor_type, r.actor_id,
                        r.action, r.entity_type, r.entity_id, r.case_id, r.outcome, r.request_id,
                        r.ip_address, r.details, r.prev_hash) THEN
                    first_broken_seq := r.seq;
                    RETURN NEXT;
                    RETURN;
                END IF;
                v_prev := r.row_hash;
                v_expected := v_expected + 1;
            END LOOP;
            first_broken_seq := NULL;
            RETURN NEXT;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION audit_logs_reject_change() RETURNS trigger
        LANGUAGE plpgsql
        AS $$ BEGIN
            RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = '42501';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs "
        "FOR EACH ROW EXECUTE FUNCTION audit_logs_reject_change()"
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_reject_change()"
    )

    # --- least-privilege grants for the runtime role --------------------------------------
    op.execute(
        "REVOKE ALL ON organizations, roles, users, user_roles, auth_sessions, audit_logs FROM PUBLIC"
    )
    op.execute(f"GRANT SELECT ON roles TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, UPDATE ON organizations TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON users, user_roles, auth_sessions TO {APP_ROLE}")
    op.execute(f"GRANT SELECT ON audit_logs TO {APP_ROLE}")
    for fn in (
        "auth_lookup_user(text)",
        "auth_lookup_session(bytea)",
        "append_audit_log(uuid, text, uuid, text, text, text, uuid, text, text, text, jsonb)",
        "verify_audit_chain()",
        "app_current_org()",
        "audit_row_hash(uuid, uuid, bigint, timestamptz, text, uuid, text, text, text, uuid, text, text, text, jsonb, text)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {APP_ROLE}")


def downgrade() -> None:
    """Destructive: drops all foundation tables and their data. Guarded by an explicit flag."""
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop foundation tables. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after taking a backup."
        )
    for fn in (
        "verify_audit_chain()",
        "append_audit_log(uuid, text, uuid, text, text, text, uuid, text, text, text, jsonb)",
        "auth_lookup_session(bytea)",
        "auth_lookup_user(text)",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
    op.drop_table("audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_reject_change()")
    op.execute(
        "DROP FUNCTION IF EXISTS audit_row_hash(uuid, uuid, bigint, timestamptz, text, uuid, "
        "text, text, text, uuid, text, text, text, jsonb, text)"
    )
    op.drop_table("auth_sessions")
    op.drop_table("user_roles")
    op.drop_table("users")
    op.drop_table("roles")
    op.drop_table("organizations")
    op.execute("DROP FUNCTION IF EXISTS app_current_org()")
