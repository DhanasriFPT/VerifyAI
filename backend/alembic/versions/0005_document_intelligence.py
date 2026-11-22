"""Milestone 4: document intelligence (OCR, quality, classification, extraction, human review).

Additive only. Original AI/OCR output is write-once; extracted-field AI columns are immutable
and only review columns may change; review history is append-only. A narrow SECURITY DEFINER
function lists cases queued for processing across tenants (used by the processing worker).

Revision ID: 0005_document_intelligence
Revises: 0004_candidate_portal
Create Date: 2026-11-18
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0005_document_intelligence"
down_revision: str | None = "0004_candidate_portal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
JSONB = pg.JSONB
GEN_UUID = sa.text("gen_random_uuid()")
NOW = sa.text("now()")

QUALITY = ("READABLE", "LOW_QUALITY", "UNREADABLE", "INCOMPLETE")
CLASSES = (
    "IDENTITY_DOCUMENT", "EXPERIENCE_LETTER", "RELIEVING_LETTER", "PAYSLIP", "OFFER_LETTER",
    "DEGREE_CERTIFICATE", "MARKSHEET", "UAN_EPFO_EVIDENCE", "RESUME", "OTHER", "UNKNOWN",
)  # fmt: skip
STATUSES = ("COMPLETED", "COMPLETED_WITH_ERRORS", "FAILED")
REVIEW = ("PENDING", "APPROVED", "EDITED", "EXTRACTION_REJECTED", "UNAVAILABLE")
ACTIONS = ("APPROVE", "EDIT", "REJECT", "UNAVAILABLE")
TABLES = ("document_analyses", "ocr_pages", "extracted_fields", "field_reviews")
WRITE_ONCE = ("document_analyses", "ocr_pages", "field_reviews")
REVIEW_COLUMNS = ("review_status", "reviewed_value", "reviewed_normalized_value", "reviewed_by",
                  "reviewed_at", "version")  # fmt: skip


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _org() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "document_analyses",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        _org(),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        sa.Column("version_id", UUID, sa.ForeignKey("document_versions.id"), nullable=False),
        sa.Column("run_no", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("declared_type", sa.String(48), nullable=False),
        sa.Column("quality", sa.String(16), nullable=False),
        sa.Column("quality_confidence", sa.Float, nullable=False),
        sa.Column("quality_reasons", JSONB, nullable=False),
        sa.Column("quality_summary", sa.Text, nullable=False),
        sa.Column("classified_type", sa.String(48), nullable=False),
        sa.Column("classification_confidence", sa.Float, nullable=False),
        sa.Column("classification_rationale", sa.Text, nullable=False),
        sa.Column("extraction_type", sa.String(48)),
        sa.Column("ocr_engine", sa.String(64), nullable=False),
        sa.Column("ocr_status", sa.String(16), nullable=False),
        sa.Column("ocr_language", sa.String(8), nullable=False),
        sa.Column("ocr_confidence", sa.Float, nullable=False),
        sa.Column("page_count", sa.Integer, nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("prompt_versions", JSONB, nullable=False),
        sa.Column("input_digests", JSONB, nullable=False),
        sa.Column("raw_ai_output", JSONB, nullable=False),
        sa.Column("errors", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(f"status IN ({_in(STATUSES)})", name="status"),
        sa.CheckConstraint(f"quality IN ({_in(QUALITY)})", name="quality"),
        sa.CheckConstraint(f"classified_type IN ({_in(CLASSES)})", name="classified_type"),
        sa.CheckConstraint(
            f"extraction_type IS NULL OR extraction_type IN ({_in(CLASSES)})",
            name="extraction_type",
        ),
        sa.UniqueConstraint("version_id", "run_no", name="uq_document_analyses_version_id_run_no"),
    )
    op.create_index("ix_document_analyses_case_id", "document_analyses", ["case_id"])
    op.create_index("ix_document_analyses_document_id", "document_analyses", ["document_id"])

    op.create_table(
        "ocr_pages",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        _org(),
        sa.Column("analysis_id", UUID, sa.ForeignKey("document_analyses.id"), nullable=False),
        sa.Column("page_no", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("width", sa.Float),
        sa.Column("height", sa.Float),
        sa.Column("lines", JSONB, nullable=False),
        sa.UniqueConstraint("analysis_id", "page_no", name="uq_ocr_pages_analysis_id_page_no"),
    )
    op.create_index("ix_ocr_pages_analysis_id", "ocr_pages", ["analysis_id"])

    op.create_table(
        "extracted_fields",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        _org(),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("analysis_id", UUID, sa.ForeignKey("document_analyses.id"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("candidate_documents.id"), nullable=False),
        sa.Column("field_name", sa.String(64), nullable=False),
        sa.Column("field_kind", sa.String(32), nullable=False),
        sa.Column("value", sa.Text),
        sa.Column("normalized_value", sa.Text),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("page", sa.Integer),
        sa.Column("evidence_text", sa.Text),
        sa.Column("bounding_box", JSONB),
        sa.Column("model_version", sa.String(160), nullable=False),
        sa.Column("flags", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("review_status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("reviewed_value", sa.Text),
        sa.Column("reviewed_normalized_value", sa.Text),
        sa.Column("reviewed_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint(f"review_status IN ({_in(REVIEW)})", name="review_status"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        sa.UniqueConstraint(
            "analysis_id", "field_name", name="uq_extracted_fields_analysis_id_field_name"
        ),
    )
    op.create_index("ix_extracted_fields_analysis_id", "extracted_fields", ["analysis_id"])
    op.create_index(
        "ix_extracted_fields_case_id_review_status",
        "extracted_fields",
        ["case_id", "review_status"],
    )

    op.create_table(
        "field_reviews",
        sa.Column("id", UUID, primary_key=True, server_default=GEN_UUID),
        _org(),
        sa.Column("case_id", UUID, sa.ForeignKey("bgv_cases.id"), nullable=False),
        sa.Column("field_id", UUID, sa.ForeignKey("extracted_fields.id"), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=False),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("original_ai_value", sa.Text),
        sa.Column("previous_value", sa.Text),
        sa.Column("corrected_value", sa.Text),
        sa.Column("corrected_normalized_value", sa.Text),
        sa.Column("reason", sa.Text),
        sa.Column("reviewer_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(f"action IN ({_in(ACTIONS)})", name="action"),
        sa.CheckConstraint(f"from_status IN ({_in(REVIEW)})", name="from_status"),
        sa.CheckConstraint(f"to_status IN ({_in(REVIEW)})", name="to_status"),
    )
    op.create_index("ix_field_reviews_field_id", "field_reviews", ["field_id"])

    for table in TABLES:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT ON document_analyses, ocr_pages, field_reviews TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON extracted_fields TO {APP_ROLE}")

    # --- integrity triggers -----------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION intelligence_write_once() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            RAISE EXCEPTION '% is write-once (original AI output is preserved)', TG_TABLE_NAME
                USING ERRCODE = '42501';
        END $$
        """
    )
    for table in WRITE_ONCE:
        op.execute(
            f"CREATE TRIGGER {table}_write_once BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
        )
    review_cols = " - ".join(f"'{c}'" for c in REVIEW_COLUMNS)
    op.execute(
        f"""
        CREATE FUNCTION extracted_fields_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'extracted fields cannot be deleted' USING ERRCODE = '42501';
            END IF;
            IF (to_jsonb(NEW) - {review_cols}) IS DISTINCT FROM (to_jsonb(OLD) - {review_cols}) THEN
                RAISE EXCEPTION 'original AI output on extracted fields is immutable'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER extracted_fields_preserve_ai_output BEFORE UPDATE OR DELETE "
        "ON extracted_fields FOR EACH ROW EXECUTE FUNCTION extracted_fields_guard()"
    )

    # --- worker lookup (cross-tenant, ids only) ----------------------------------------------
    op.execute(
        """
        CREATE FUNCTION pending_processing_cases(p_limit integer)
        RETURNS TABLE (organization_id uuid, case_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT c.organization_id, c.id FROM bgv_cases c
            JOIN organizations o ON o.id = c.organization_id AND o.status = 'ACTIVE'
            WHERE c.status = 'AI_PROCESSING'
            ORDER BY c.status_changed_at
            LIMIT least(greatest(p_limit, 1), 500)
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION pending_processing_cases(integer) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION pending_processing_cases(integer) TO {APP_ROLE}")


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop AI output and review history. Set "
            "VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a disposable database after a backup."
        )
    op.execute("DROP FUNCTION IF EXISTS pending_processing_cases(integer)")
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS extracted_fields_guard()")
    op.execute("DROP FUNCTION IF EXISTS intelligence_write_once()")
