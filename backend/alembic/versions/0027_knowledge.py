"""VerifyAI Assistant: approved guides (knowledge documents) and their searchable parts.

Additive only. Tenant-isolated (RLS). Text is write-once: a change is a new version. The app role
may only update the approval and retirement columns, and at most one version of a guide is
approved at a time. Search uses PostgreSQL full-text search (no extension needed).

Revision ID: 0027_knowledge
Revises: 0026_chat
Create Date: 2026-12-03
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0027_knowledge"
down_revision: str | None = "0026_chat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
NOW = sa.text("now()")
TABLES = ("knowledge_documents", "knowledge_chunks")


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("document_key", sa.String(80), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("audiences", pg.JSONB, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("approved_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("retired_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('DRAFT', 'APPROVED', 'RETIRED')", name="status"),
        sa.CheckConstraint("origin IN ('STARTER', 'ORGANIZATION')", name="origin"),
        sa.CheckConstraint("version_no >= 1", name="version_no"),
        sa.CheckConstraint("char_length(body) BETWEEN 20 AND 20000", name="body_length"),
        sa.CheckConstraint(
            "jsonb_typeof(audiences) = 'array' AND jsonb_array_length(audiences) >= 1",
            name="audiences",
        ),
        sa.CheckConstraint(
            "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name="approved",
        ),
        sa.CheckConstraint("(status = 'RETIRED') = (retired_at IS NOT NULL)", name="retired"),
        sa.UniqueConstraint("organization_id", "document_key", "version_no"),
    )
    op.create_index(
        "uq_knowledge_documents_one_approved", "knowledge_documents",
        ["organization_id", "document_key"], unique=True,
        postgresql_where=sa.text("status = 'APPROVED'"),
    )  # fmt: skip
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_id", UUID, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("document_id", UUID, sa.ForeignKey("knowledge_documents.id"), nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("heading", sa.String(160), nullable=False),
        sa.Column("chunk_text", sa.String(500), nullable=False),
        sa.Column("search_text", sa.Text, nullable=False),
        sa.Column(
            "search_vector", pg.TSVECTOR,
            sa.Computed("to_tsvector('english'::regconfig, search_text)", persisted=True),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("document_id", "chunk_index"),
    )  # fmt: skip
    for table in TABLES:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")
    op.execute(
        "GRANT UPDATE (status, approved_by, approved_at, retired_by, retired_at) "
        f"ON knowledge_documents TO {APP_ROLE}"
    )
    op.execute(
        "CREATE TRIGGER knowledge_chunks_write_once BEFORE UPDATE OR DELETE ON knowledge_chunks "
        "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop knowledge documents. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "only on a disposable database after a backup."
        )
    for table in reversed(TABLES):
        op.drop_table(table)
