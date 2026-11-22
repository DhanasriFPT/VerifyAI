"""Milestone 6: AI explanations, clarifications, discrepancy resolutions, preliminary reports.

Additive only (no existing table is altered). All new tables are tenant-scoped (RLS),
insert-only for the application role and write-once by trigger.

Revision ID: 0007_human_review_and_report
Revises: 0006_preliminary_comparison
Create Date: 2026-11-19
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0007_human_review_and_report"
down_revision: str | None = "0006_preliminary_comparison"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
JSONB = pg.JSONB
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")

OUTCOMES = ("NO_MISMATCH_DETECTED", "REVIEW_REQUIRED", "INCOMPLETE")
RESOLUTIONS = (
    "CANDIDATE_DATA_CORRECTED", "AI_EXTRACTION_CORRECTED", "ADDITIONAL_EVIDENCE_RECEIVED",
    "ACCEPTABLE_EXPLANATION", "NO_MATERIAL_DIFFERENCE", "INSUFFICIENT_EVIDENCE",
    "REQUIRES_AUTHORITATIVE_VERIFICATION",
)  # fmt: skip
TABLES = (
    "discrepancy_explanations", "clarification_requests", "clarification_responses",
    "clarification_attachments", "discrepancy_resolutions", "preliminary_reports",
    "report_approvals",
)  # fmt: skip


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID)


def _org() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False)


def _case() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False)


def _user(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, UUID, sa.ForeignKey("users.id"), nullable=False)


def _created() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW)


def upgrade() -> None:
    op.create_table(
        "discrepancy_explanations",
        _id(), _org(), _case(),
        sa.Column("run_id", UUID, sa.ForeignKey("comparison_runs.id"), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("discrepancy_id", UUID, sa.ForeignKey("discrepancies.id")),
        sa.Column("section_key", sa.String(80)),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("input_sha256", sa.String(64), nullable=False),
        sa.Column("fallback_reason", sa.String(64)),
        _user("generated_by"), _created(),
        sa.CheckConstraint("scope IN ('DISCREPANCY', 'SECTION')", name="scope"),
        sa.CheckConstraint("source IN ('AI', 'TEMPLATE')", name="source"),
        sa.CheckConstraint(
            "(scope = 'DISCREPANCY') = (discrepancy_id IS NOT NULL)", name="scope_target"
        ),
    )  # fmt: skip
    op.create_index("ix_discrepancy_explanations_run_id", "discrepancy_explanations", ["run_id"])

    op.create_table(
        "clarification_requests",
        _id(), _org(), _case(),
        sa.Column("run_id", UUID, sa.ForeignKey("comparison_runs.id"), nullable=False),
        sa.Column("discrepancy_ids", JSONB, nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("invitation_id", UUID, sa.ForeignKey("case_invitations.id")),
        _user("requested_by"), _created(),
        sa.CheckConstraint(
            "jsonb_typeof(discrepancy_ids) = 'array' AND jsonb_array_length(discrepancy_ids) >= 1",
            name="discrepancies_required",
        ),
        sa.CheckConstraint("char_length(message) BETWEEN 10 AND 2000", name="message_length"),
    )  # fmt: skip

    op.create_table(
        "clarification_responses",
        _id(), _org(), _case(),
        sa.Column("request_id", UUID, sa.ForeignKey("clarification_requests.id"), nullable=False),
        sa.Column("response_text", sa.Text, nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("candidates.id"), nullable=False),
        _created(),
        sa.UniqueConstraint("request_id", name="uq_clarification_responses_request_id"),
        sa.CheckConstraint(
            "char_length(response_text) BETWEEN 1 AND 4000", name="response_length"
        ),
    )  # fmt: skip

    op.create_table(
        "clarification_attachments",
        _id(), _org(), _case(),
        sa.Column("request_id", UUID, sa.ForeignKey("clarification_requests.id"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        _created(),
        sa.UniqueConstraint("document_id", name="uq_clarification_attachments_document_id"),
    )  # fmt: skip
    op.create_index(
        "ix_clarification_attachments_request_id", "clarification_attachments", ["request_id"]
    )

    op.create_table(
        "discrepancy_resolutions",
        _id(), _org(), _case(),
        sa.Column("discrepancy_id", UUID, sa.ForeignKey("discrepancies.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("supersedes_id", UUID, sa.ForeignKey("discrepancy_resolutions.id")),
        sa.Column("resolution", sa.String(48), nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        _user("resolved_by"), _created(),
        sa.CheckConstraint(f"resolution IN ({_in(RESOLUTIONS)})", name="resolution"),
        sa.CheckConstraint("char_length(note) BETWEEN 10 AND 2000", name="note_length"),
        sa.UniqueConstraint(
            "discrepancy_id", "version_no", name="uq_discrepancy_resolutions_discrepancy_id_version_no"
        ),
    )  # fmt: skip
    op.create_index(
        "ix_discrepancy_resolutions_discrepancy_id", "discrepancy_resolutions", ["discrepancy_id"]
    )

    op.create_table(
        "preliminary_reports",
        _id(), _org(), _case(),
        sa.Column("run_id", UUID, sa.ForeignKey("comparison_runs.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("content", JSONB, nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        _user("generated_by"), _created(),
        sa.CheckConstraint(f"outcome IN ({_in(OUTCOMES)})", name="outcome"),
        sa.CheckConstraint("content ? 'disclaimer'", name="disclaimer_present"),
        sa.UniqueConstraint(
            "case_id", "version_no", name="uq_preliminary_reports_case_id_version_no"
        ),
    )  # fmt: skip

    op.create_table(
        "report_approvals",
        _id(), _org(), _case(),
        sa.Column("report_id", UUID, sa.ForeignKey("preliminary_reports.id"), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("statement", sa.Text, nullable=False),
        _user("approved_by"), _created(),
        sa.UniqueConstraint("report_id", name="uq_report_approvals_report_id"),
        sa.CheckConstraint(f"outcome IN ({_in(OUTCOMES)})", name="outcome"),
    )  # fmt: skip

    for table in TABLES:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
        op.create_index(f"ix_{table}_case_id", table, ["case_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")
        op.execute(
            f"CREATE TRIGGER {table}_write_once BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
        )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop review history and reports. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    for table in reversed(TABLES):
        op.drop_table(table)
