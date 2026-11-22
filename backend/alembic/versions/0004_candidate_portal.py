"""Milestone 3: candidate portal, consent, candidate-provided information and documents.

Additive only: new tables, two nullable case columns, narrow SECURITY DEFINER lookups for the
pre-tenant invitation/session steps, and integrity triggers:

* consent records are never deleted and may only change GIVEN -> WITHDRAWN;
* document versions are write-once (no UPDATE/DELETE) so original files are preserved;
* a case cannot enter AI_PROCESSING unless the candidate's consent is active.

Revision ID: 0004_candidate_portal
Revises: 0003_case_management
Create Date: 2026-11-18
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0004_candidate_portal"
down_revision: str | None = "0003_case_management"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")

EVIDENCE_TYPES = (
    "IDENTITY_DOCUMENT", "RESUME", "OFFER_LETTER", "EXPERIENCE_LETTER", "RELIEVING_LETTER",
    "PAYSLIP", "DEGREE_CERTIFICATE", "MARKSHEET", "UAN_EPFO_EVIDENCE",
)  # fmt: skip

TABLES = (
    "candidate_sessions",
    "consent_records",
    "candidate_profiles",
    "candidate_employments",
    "candidate_educations",
    "candidate_documents",
    "document_versions",
)


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID)


def _org() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False)


def _case() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False)


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=NOW)


def _audit_cols() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        _ts("created_at"),
        _ts("updated_at"),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
    ]


def upgrade() -> None:
    op.add_column("bgv_cases", sa.Column("information_completed_at", sa.DateTime(timezone=True)))
    op.add_column("bgv_cases", sa.Column("submitted_at", sa.DateTime(timezone=True)))

    op.create_table(
        "candidate_sessions",
        _id(),
        _org(),
        _case(),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("invitation_id", UUID, sa.ForeignKey("case_invitations.id"), nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("csrf_token_hash", sa.LargeBinary, nullable=False),
        _ts("created_at"),
        _ts("last_seen_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.String(32)),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("user_agent", sa.String(256)),
        sa.UniqueConstraint("token_hash", name="uq_candidate_sessions_token_hash"),
    )

    op.create_table(
        "consent_records",
        _id(),
        _org(),
        _case(),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("notice_version", sa.String(32), nullable=False),
        sa.Column("notice_sha256", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("user_agent", sa.String(256)),
        sa.CheckConstraint("state IN ('GIVEN','WITHDRAWN')", name="state"),
        sa.CheckConstraint(
            "(state = 'WITHDRAWN') = (withdrawn_at IS NOT NULL)", name="withdrawn_consistency"
        ),
    )
    op.create_index(
        "uq_consent_records_active_case",
        "consent_records",
        ["case_id"],
        unique=True,
        postgresql_where=sa.text("state = 'GIVEN'"),
    )

    op.create_table(
        "candidate_profiles",
        _id(),
        _org(),
        _case(),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("other_names", sa.String(200)),
        sa.Column("date_of_birth", sa.Date, nullable=False),
        sa.Column("phone", sa.String(32), nullable=False),
        sa.Column("address_line1", sa.String(200), nullable=False),
        sa.Column("address_line2", sa.String(200)),
        sa.Column("city", sa.String(120), nullable=False),
        sa.Column("state", sa.String(120), nullable=False),
        sa.Column("postal_code", sa.String(16), nullable=False),
        sa.Column("country", sa.String(80), nullable=False),
        sa.Column("uan", sa.String(12)),
        *_audit_cols(),
        sa.UniqueConstraint("case_id", name="uq_candidate_profiles_case_id"),
    )

    op.create_table(
        "candidate_employments",
        _id(),
        _org(),
        _case(),
        sa.Column("employer_name", sa.String(200), nullable=False),
        sa.Column("employee_id", sa.String(64)),
        sa.Column("designation", sa.String(120), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date),
        sa.Column("location", sa.String(120)),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        *_audit_cols(),
        sa.CheckConstraint("end_date IS NULL OR end_date >= start_date", name="date_order"),
    )

    op.create_table(
        "candidate_educations",
        _id(),
        _org(),
        _case(),
        sa.Column("institution", sa.String(200), nullable=False),
        sa.Column("university", sa.String(200)),
        sa.Column("degree", sa.String(120), nullable=False),
        sa.Column("specialization", sa.String(120)),
        sa.Column("registration_number", sa.String(64)),
        sa.Column("graduation_year", sa.Integer, nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        *_audit_cols(),
        sa.CheckConstraint("graduation_year BETWEEN 1950 AND 2100", name="graduation_year"),
    )

    evidence_in = ", ".join(f"'{e}'" for e in EVIDENCE_TYPES)
    op.create_table(
        "candidate_documents",
        _id(),
        _org(),
        _case(),
        sa.Column("document_type", sa.String(48), nullable=False),
        sa.Column("employment_id", UUID, sa.ForeignKey("candidate_employments.id")),
        sa.Column("education_id", UUID, sa.ForeignKey("candidate_educations.id")),
        _ts("created_at"),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(f"document_type IN ({evidence_in})", name="document_type"),
        sa.CheckConstraint(
            "employment_id IS NULL OR education_id IS NULL", name="single_related_entry"
        ),
    )

    op.create_table(
        "document_versions",
        _id(),
        _org(),
        _case(),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("encryption", sa.String(32), nullable=False),
        sa.Column("encryption_key_id", sa.String(32), nullable=False),
        sa.Column("scan_status", sa.String(16), nullable=False),
        sa.Column("scan_engine", sa.String(64), nullable=False),
        sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uploaded_by_type", sa.String(16), nullable=False),
        sa.Column("uploaded_by_id", UUID),
        _ts("uploaded_at"),
        sa.CheckConstraint(
            "content_type IN ('application/pdf','image/png','image/jpeg')", name="content_type"
        ),
        sa.CheckConstraint("size_bytes > 0", name="size_positive"),
        sa.CheckConstraint("scan_status IN ('CLEAN')", name="scan_status"),
        sa.CheckConstraint("uploaded_by_type IN ('CANDIDATE','USER')", name="uploaded_by_type"),
        sa.UniqueConstraint(
            "document_id", "version_no", name="uq_document_versions_document_id_version_no"
        ),
        sa.UniqueConstraint("storage_key", name="uq_document_versions_storage_key"),
    )
    op.create_index(
        "ix_document_versions_case_id_sha256", "document_versions", ["case_id", "sha256"]
    )
    op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])

    for table in TABLES:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
        if table not in ("candidate_profiles", "document_versions"):
            op.create_index(f"ix_{table}_case_id", table, ["case_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
    # No DELETE grants anywhere: candidate data is soft-removed, versions/consents are immutable.
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON candidate_sessions, consent_records, candidate_profiles, "
        f"candidate_employments, candidate_educations, candidate_documents TO {APP_ROLE}"
    )
    op.execute(f"GRANT SELECT, INSERT ON document_versions TO {APP_ROLE}")

    # --- integrity triggers -----------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION document_versions_reject_change() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            RAISE EXCEPTION 'document_versions is write-once' USING ERRCODE = '42501';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER document_versions_write_once BEFORE UPDATE OR DELETE ON document_versions "
        "FOR EACH ROW EXECUTE FUNCTION document_versions_reject_change()"
    )
    op.execute(
        """
        CREATE FUNCTION consent_records_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'consent records cannot be deleted' USING ERRCODE = '42501';
            END IF;
            IF OLD.state <> 'GIVEN' OR NEW.state <> 'WITHDRAWN'
               OR (to_jsonb(NEW) - 'state' - 'withdrawn_at')
                  IS DISTINCT FROM (to_jsonb(OLD) - 'state' - 'withdrawn_at') THEN
                RAISE EXCEPTION 'consent records may only change from GIVEN to WITHDRAWN'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER consent_records_append_only BEFORE UPDATE OR DELETE ON consent_records "
        "FOR EACH ROW EXECUTE FUNCTION consent_records_guard()"
    )
    # Preliminary AI processing requires active consent (defence in depth for the service check).
    op.execute(
        """
        CREATE FUNCTION bgv_cases_require_consent_for_ai() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            IF NEW.status = 'AI_PROCESSING' AND OLD.status IS DISTINCT FROM 'AI_PROCESSING'
               AND NOT EXISTS (SELECT 1 FROM consent_records c
                               WHERE c.case_id = NEW.id AND c.state = 'GIVEN') THEN
                RAISE EXCEPTION 'preliminary AI processing requires active candidate consent'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER bgv_cases_consent_gate BEFORE UPDATE OF status ON bgv_cases "
        "FOR EACH ROW EXECUTE FUNCTION bgv_cases_require_consent_for_ai()"
    )

    # --- pre-tenant lookups (narrow SECURITY DEFINER functions) ------------------------------
    op.execute(
        """
        CREATE FUNCTION candidate_lookup_invitation(p_digest bytea)
        RETURNS TABLE (invitation_id uuid, organization_id uuid, case_id uuid,
                       expires_at timestamptz, accepted_at timestamptz, revoked_at timestamptz,
                       org_status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT i.id, i.organization_id, i.case_id, i.expires_at, i.accepted_at,
                   i.revoked_at, o.status::text
            FROM case_invitations i JOIN organizations o ON o.id = i.organization_id
            WHERE i.token_hash = p_digest
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION candidate_lookup_session(p_digest bytea)
        RETURNS TABLE (session_id uuid, organization_id uuid, case_id uuid, candidate_id uuid,
                       csrf_token_hash bytea, last_seen_at timestamptz, expires_at timestamptz,
                       revoked_at timestamptz, org_status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT s.id, s.organization_id, s.case_id, s.candidate_id, s.csrf_token_hash,
                   s.last_seen_at, s.expires_at, s.revoked_at, o.status::text
            FROM candidate_sessions s JOIN organizations o ON o.id = s.organization_id
            WHERE s.token_hash = p_digest
        $$
        """
    )
    for fn in ("candidate_lookup_invitation(bytea)", "candidate_lookup_session(bytea)"):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop candidate portal data (consents, documents). Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.execute("DROP FUNCTION IF EXISTS candidate_lookup_session(bytea)")
    op.execute("DROP FUNCTION IF EXISTS candidate_lookup_invitation(bytea)")
    op.execute("DROP TRIGGER IF EXISTS bgv_cases_consent_gate ON bgv_cases")
    op.execute("DROP FUNCTION IF EXISTS bgv_cases_require_consent_for_ai()")
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS consent_records_guard()")
    op.execute("DROP FUNCTION IF EXISTS document_versions_reject_change()")
    op.drop_column("bgv_cases", "submitted_at")
    op.drop_column("bgv_cases", "information_completed_at")
