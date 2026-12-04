"""Alembic environment.

Connection URL precedence: ``-x db_url=...`` > ``config.sqlalchemy.url`` (set programmatically by
tests) > ``VERIFYAI_MIGRATION_DATABASE_URL`` (environment or backend/.env).
Migrations run as the schema-owner role, never as the runtime app role.
"""

from __future__ import annotations

import os
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

from verifyai.db.base import Base
from verifyai.modules.agents import models as _agent_models  # noqa: F401
from verifyai.modules.assistant import models as _assistant_models  # noqa: F401
from verifyai.modules.audit import models as _audit_models  # noqa: F401  (register tables)
from verifyai.modules.candidate_portal import models as _portal_models  # noqa: F401
from verifyai.modules.cases import models as _case_models  # noqa: F401
from verifyai.modules.chat import models as _chat_models  # noqa: F401
from verifyai.modules.discrepancies import models as _discrepancy_models  # noqa: F401
from verifyai.modules.discrepancies import review_models as _review_models  # noqa: F401
from verifyai.modules.documents import models as _document_models  # noqa: F401
from verifyai.modules.identity import models as _identity_models  # noqa: F401
from verifyai.modules.integrations import models as _integration_models  # noqa: F401
from verifyai.modules.intelligence import models as _intelligence_models  # noqa: F401
from verifyai.modules.knowledge import models as _knowledge_models  # noqa: F401
from verifyai.modules.screening import models as _screening_models  # noqa: F401
from verifyai.modules.templates import models as _template_models  # noqa: F401

config = context.config
target_metadata = Base.metadata


def _dotenv_value(key: str) -> str | None:
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if not env_file.exists():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return None


def _url() -> str:
    url = (
        context.get_x_argument(as_dictionary=True).get("db_url")
        or config.get_main_option("sqlalchemy.url")
        or os.environ.get("VERIFYAI_MIGRATION_DATABASE_URL")
        or _dotenv_value("VERIFYAI_MIGRATION_DATABASE_URL")
    )
    if not url:
        raise RuntimeError("Set VERIFYAI_MIGRATION_DATABASE_URL (schema-owner role).")
    return url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
