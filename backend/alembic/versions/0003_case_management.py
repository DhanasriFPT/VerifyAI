"""Milestone 2: candidate profile fields, case assignment/due date/cancellation, required
evidence and candidate invitations.

Additive only. Existing (synthetic) candidates receive a generated candidate code; no data is
deleted. New columns that cannot be inferred for existing rows stay NULL rather than being
fabricated.

Revision ID: 0003_case_management
Revises: 0002_cases_foundation
Create Date: 2026-11-18
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0003_case_management"
down_revision: str | None = "0002_cases_foundation"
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


def upgrade() -> None:
    # --- candidates: profile fields + human-readable candidate code -----------------------
    op.add_column("candidates", sa.Column("candidate_code", sa.String(32)))
    op.add_column("candidates", sa.Column("phone", sa.String(32)))
    op.add_column("candidates", sa.Column("position", sa.String(120)))
    op.add_column("candidates", sa.Column("department", sa.String(120)))
    op.add_column("candidates", sa.Column("location", sa.String(120)))
    op.add_column("candidates", sa.Column("expected_joining_date", sa.Date))
    op.execute(
        """
        UPDATE candidates c SET candidate_code = 'CAND-' || lpad(n.rn::text, 5, '0')
        FROM (SELECT id, row_number() OVER (PARTITION BY organization_id
                                             ORDER BY created_at, id) AS rn
              FROM candidates) n
        WHERE c.id = n.id AND c.candidate_code IS NULL
        """
    )
    op.alter_column("candidates", "candidate_code", nullable=False)
    op.create_unique_constraint(
        "uq_candidates_organization_id_candidate_code",
        "candidates",
        ["organization_id", "candidate_code"],
    )

    # --- bgv_cases: assignment, due date, cancellation -----------------------------------
    op.add_column("bgv_cases", sa.Column("assigned_hr_id", UUID, sa.ForeignKey("users.id")))
    op.add_column("bgv_cases", sa.Column("due_date", sa.Date))
    op.add_column("bgv_cases", sa.Column("cancelled_at", sa.DateTime(timezone=True)))
    op.add_column("bgv_cases", sa.Column("cancellation_reason", sa.Text))
    # Existing cancelled rows get their status-change time as the cancellation time.
    op.execute(
        "UPDATE bgv_cases SET cancelled_at = status_changed_at "
        "WHERE status = 'CANCELLED' AND cancelled_at IS NULL"
    )
    op.create_check_constraint(
        "cancelled_consistency", "bgv_cases", "(status = 'CANCELLED') = (cancelled_at IS NOT NULL)"
    )
    op.create_index("ix_bgv_cases_assigned_hr_id", "bgv_cases", ["assigned_hr_id"])

    # --- required evidence -----------------------------------------------------------------
    evidence_in = ", ".join(f"'{e}'" for e in EVIDENCE_TYPES)
    op.create_table(
        "verification_requirements",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("document_type", sa.String(48), nullable=False),
        sa.Column("is_required", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("updated_by", UUID),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(f"document_type IN ({evidence_in})", name="document_type"),
        sa.UniqueConstraint(
            "case_id", "document_type", name="uq_verification_requirements_case_id_document_type"
        ),
    )
    op.create_index(
        "ix_verification_requirements_organization_id",
        "verification_requirements",
        ["organization_id"],
    )
    op.create_index(
        "ix_verification_requirements_case_id", "verification_requirements", ["case_id"]
    )

    # --- invitations -----------------------------------------------------------------------
    op.create_table(
        "case_invitations",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("sent_to_email", sa.String(320), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("created_by", UUID),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.String(32)),
        sa.UniqueConstraint("token_hash", name="uq_case_invitations_token_hash"),
    )
    op.create_index("ix_case_invitations_organization_id", "case_invitations", ["organization_id"])
    op.create_index("ix_case_invitations_case_id", "case_invitations", ["case_id"])

    for table in ("verification_requirements", "case_invitations"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop case-management data. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after taking a backup."
        )
    op.drop_table("case_invitations")
    op.drop_table("verification_requirements")
    op.drop_index("ix_bgv_cases_assigned_hr_id", "bgv_cases")
    op.drop_constraint("ck_bgv_cases_cancelled_consistency", "bgv_cases")
    for col in ("cancellation_reason", "cancelled_at", "due_date", "assigned_hr_id"):
        op.drop_column("bgv_cases", col)
    op.drop_constraint("uq_candidates_organization_id_candidate_code", "candidates")
    for col in (
        "expected_joining_date", "location", "department", "position", "phone", "candidate_code",
    ):  # fmt: skip
        op.drop_column("candidates", col)
