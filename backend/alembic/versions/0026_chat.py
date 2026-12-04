"""VerifyAI Assistant: conversations, messages, citations and feedback.

Additive only: four new tables. All are tenant-isolated (RLS). Messages, citations and feedback
are write-once. A conversation belongs to one staff user or one candidate, and its case can be
set once and never changed.

Revision ID: 0026_chat
Revises: 0025_automatic_draft_report
Create Date: 2026-12-03
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0026_chat"
down_revision: str | None = "0025_automatic_draft_report"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("VERIFYAI_DB_APP_ROLE", "verifyai_app")
UUID = pg.UUID(as_uuid=True)
TABLES = ("chat_conversations", "chat_messages", "chat_citations", "chat_feedback")
WRITE_ONCE = TABLES[1:]


def _id() -> Any:
    return sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _fk(name: str, target: str, *, nullable: bool = False) -> Any:
    return sa.Column(name, UUID, sa.ForeignKey(target), nullable=nullable)


def _when(name: str = "created_at") -> Any:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def upgrade() -> None:
    op.create_table(
        "chat_conversations",
        _id(),
        _fk("organization_id", "organizations.id"),
        _fk("user_id", "users.id", nullable=True),
        _fk("candidate_id", "candidates.id", nullable=True),
        _fk("case_id", "bgv_cases.id", nullable=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        _when(),
        _when("updated_at"),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name="status"),
        sa.CheckConstraint("(user_id IS NULL) <> (candidate_id IS NULL)", name="one_owner"),
        sa.CheckConstraint("candidate_id IS NULL OR case_id IS NOT NULL", name="candidate_case"),
        sa.CheckConstraint("(status = 'ARCHIVED') = (archived_at IS NOT NULL)", name="archived"),
    )
    op.create_table(
        "chat_messages",
        _id(),
        _fk("organization_id", "organizations.id"),
        _fk("conversation_id", "chat_conversations.id"),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("sender_type", sa.String(16), nullable=False),
        sa.Column("message_type", sa.String(16), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("structured_content", pg.JSONB),
        sa.Column("intent", sa.String(32)),
        sa.Column("model_name", sa.String(128)),
        sa.Column("prompt_version", sa.String(32)),
        sa.Column("request_id", sa.String(64)),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("token_usage", pg.JSONB),
        sa.Column("error_code", sa.String(64)),
        _when(),
        sa.CheckConstraint("sender_type IN ('USER', 'ASSISTANT')", name="sender_type"),
        sa.CheckConstraint(
            "message_type IN ('QUESTION', 'ANSWER', 'HELP', 'REFUSAL', 'NO_EVIDENCE')",
            name="message_type",
        ),
        sa.CheckConstraint("char_length(content) BETWEEN 1 AND 4000", name="content_length"),
        sa.UniqueConstraint("conversation_id", "position"),
    )
    op.create_table(
        "chat_citations",
        _id(),
        _fk("organization_id", "organizations.id"),
        _fk("message_id", "chat_messages.id"),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("display_label", sa.String(200), nullable=False),
        sa.Column("section_reference", sa.String(120)),
        sa.Column("metadata", pg.JSONB),
        _when(),
        sa.UniqueConstraint("message_id", "position"),
    )
    op.create_table(
        "chat_feedback",
        _id(),
        _fk("organization_id", "organizations.id"),
        _fk("message_id", "chat_messages.id"),
        _fk("user_id", "users.id", nullable=True),
        _fk("candidate_id", "candidates.id", nullable=True),
        sa.Column("rating", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(48)),
        sa.Column("comment", sa.String(500)),
        _when(),
        sa.CheckConstraint("rating IN ('UP', 'DOWN')", name="rating"),
        sa.CheckConstraint("(user_id IS NULL) <> (candidate_id IS NULL)", name="one_owner"),
        sa.UniqueConstraint("message_id"),
    )
    for column in ("organization_id", "user_id", "candidate_id", "case_id"):
        op.create_index(f"ix_chat_conversations_{column}", "chat_conversations", [column])
    for table in WRITE_ONCE:
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])
    op.create_index("ix_chat_messages_created_at", "chat_messages", ["created_at"])

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO {APP_ROLE} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")
    for table in WRITE_ONCE:
        op.execute(
            f"CREATE TRIGGER {table}_write_once BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION intelligence_write_once()"
        )
    op.execute(
        "GRANT UPDATE (title, status, case_id, updated_at, archived_at) "
        f"ON chat_conversations TO {APP_ROLE}"
    )
    op.execute(
        """
        CREATE FUNCTION chat_conversations_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'conversations are archived, not deleted' USING ERRCODE = '42501';
            END IF;
            IF OLD.case_id IS NOT NULL AND NEW.case_id IS DISTINCT FROM OLD.case_id THEN
                RAISE EXCEPTION 'the case of a conversation cannot change' USING ERRCODE = '42501';
            END IF;
            IF (NEW.organization_id, NEW.user_id, NEW.candidate_id)
               IS DISTINCT FROM (OLD.organization_id, OLD.user_id, OLD.candidate_id) THEN
                RAISE EXCEPTION 'the owner of a conversation cannot change'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER chat_conversations_guard BEFORE UPDATE OR DELETE ON chat_conversations "
        "FOR EACH ROW EXECUTE FUNCTION chat_conversations_guard()"
    )


def downgrade() -> None:
    if os.environ.get("VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing to drop chat history. Set VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only on a "
            "disposable database after a backup."
        )
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DROP FUNCTION chat_conversations_guard()")
