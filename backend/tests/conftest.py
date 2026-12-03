"""Shared fixtures.

Integration tests run against the disposable ``verifyai_test`` database (never the dev DB). Each
test creates its own uniquely named synthetic tenants, so no cleanup/deletion is required.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.security import hash_password
from verifyai.main import create_app
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.documents.storage import generate_key
from verifyai.modules.identity.models import Organization, Role, User, UserRole

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_PASSWORD = "Synthetic-Test-Pass-123"
_PASSWORD_HASH = hash_password(TEST_PASSWORD)


def _env(key: str) -> str | None:
    if os.environ.get(key):
        return os.environ[key]
    env_file = BACKEND_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    return None


def _require(key: str) -> str:
    value = _env(key)
    if not value:
        pytest.skip(f"{key} not configured - integration tests need the local test database")
    if "verifyai_test" not in value:
        pytest.exit(f"{key} must point at the disposable verifyai_test database", returncode=2)
    return value


@pytest.fixture(scope="session")
def test_db_urls() -> tuple[str, str]:
    return _require("VERIFYAI_TEST_DATABASE_URL"), _require("VERIFYAI_TEST_MIGRATION_DATABASE_URL")


@pytest.fixture(scope="session")
def migrated(test_db_urls: tuple[str, str]) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", test_db_urls[1].replace("%", "%%"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def owner_engine(test_db_urls: tuple[str, str], migrated: None) -> Iterator[Engine]:
    """Schema-owner connection for test setup and tamper simulations (bypasses RLS)."""
    engine = create_engine(test_db_urls[1])
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine(test_db_urls: tuple[str, str], migrated: None) -> Iterator[Engine]:
    """Runtime app-role connection (subject to RLS and grants)."""
    engine = create_engine(test_db_urls[0])
    yield engine
    engine.dispose()


@pytest.fixture
def settings(test_db_urls: tuple[str, str], migrated: None, tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        # Most tests start the agents themselves; test_automatic_analysis switches this on.
        auto_ai_analysis=False,
        auto_draft_report=False,
        database_url=test_db_urls[0],
        migration_database_url=test_db_urls[1],
        cookie_secure=False,
        notifier="memory",
        log_json=False,
        log_level="WARNING",
        document_encryption_key=generate_key(),  # per-test synthetic key
        document_storage_dir=str(tmp_path / "documents"),
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def make_client(app: FastAPI) -> Iterator[object]:
    """Factory for additional independent clients (separate cookie jars)."""
    clients: list[TestClient] = []

    def _make() -> TestClient:
        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@dataclass
class Tenant:
    org_id: uuid.UUID
    slug: str
    users: dict[str, tuple[uuid.UUID, str]] = field(default_factory=dict)

    def email(self, role: str) -> str:
        return self.users[role][1]

    def user_id(self, role: str) -> uuid.UUID:
        return self.users[role][0]


@pytest.fixture
def make_tenant(owner_engine: Engine) -> object:
    def _make(
        roles: tuple[str, ...] = ("ADMIN", "HR_RECRUITER", "BGV_ANALYST", "AUDITOR"),
        org: Tenant | None = None,
    ) -> Tenant:
        """Create a tenant with one user per role, or add users to an existing ``org``."""
        suffix = uuid.uuid4().hex[:10]
        with Session(owner_engine) as db:
            role_ids = {r.code: r.id for r in db.execute(select(Role)).scalars()}
            if org is None:
                new_org = Organization(slug=f"t-{suffix}", name=f"Test Tenant {suffix} (Synthetic)")
                db.add(new_org)
                db.flush()
                tenant = Tenant(org_id=new_org.id, slug=new_org.slug)
            else:
                tenant = Tenant(org_id=org.org_id, slug=org.slug)
            for role in roles:
                email = f"{role.lower()}.{suffix}@tenant-{suffix}.example.com"
                user = User(
                    organization_id=tenant.org_id,
                    email=email,
                    full_name=f"Synthetic {role.title()}",
                    password_hash=_PASSWORD_HASH,
                )
                db.add(user)
                db.flush()
                db.add(
                    UserRole(organization_id=tenant.org_id, user_id=user.id, role_id=role_ids[role])
                )
                tenant.users[role] = (user.id, email)
            db.commit()
        return tenant

    return _make


def login(client: TestClient, email: str, password: str = TEST_PASSWORD) -> TestClient:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return client


def csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("verifyai_csrf")
    assert token, "CSRF cookie missing"
    return {"X-CSRF-Token": token}


@pytest.fixture
def make_case(owner_engine: Engine) -> object:
    """Insert a synthetic candidate + case directly (case-creation APIs arrive in Milestone 2)."""

    def _make(
        tenant: Tenant,
        status: str,
        outcome: str | None = None,
        analyst: uuid.UUID | None = None,
        name: str = "Synthetic Candidate",
    ) -> uuid.UUID:
        suffix = uuid.uuid4().hex[:10]
        with Session(owner_engine) as db:
            candidate = Candidate(
                organization_id=tenant.org_id,
                candidate_code=f"CAND-T{suffix}",
                full_name=name,
                email=f"cand.{suffix}@synthetic-candidate.example.com",
            )
            db.add(candidate)
            db.flush()
            case = BgvCase(
                organization_id=tenant.org_id,
                candidate_id=candidate.id,
                case_reference=f"T-{suffix}",
                status=status,
                preliminary_outcome=outcome,
                assigned_analyst_id=analyst,
                cancelled_at=datetime.now(UTC) if status == "CANCELLED" else None,
            )
            db.add(case)
            db.commit()
            return case.id

    return _make
