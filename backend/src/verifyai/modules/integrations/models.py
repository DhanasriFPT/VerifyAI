"""External HR-system integrations (Zoho People): connection settings and sync history.

The refresh token is stored only as AES-GCM ciphertext; access tokens are never stored.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from verifyai.db.base import Base, Timestamps, UUIDPrimaryKey


class Provider(StrEnum):
    ZOHO_PEOPLE = "ZOHO_PEOPLE"


class ConnectionStatus(StrEnum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    ERROR = "ERROR"  # was connected; Zoho no longer accepts the credentials -> reconnect


class CredentialSource(StrEnum):
    OAUTH = "OAUTH"  # browser consent flow; refresh token stored encrypted
    ENVIRONMENT = "ENVIRONMENT"  # ZOHO_REFRESH_TOKEN from the server environment; not stored


class SyncKind(StrEnum):
    CONNECTION_TEST = "CONNECTION_TEST"
    EMPLOYEE_IMPORT = "EMPLOYEE_IMPORT"
    STATUS_PUSH = "STATUS_PUSH"
    WEBHOOK = "WEBHOOK"
    EMPLOYEE_PREVIEW = "EMPLOYEE_PREVIEW"  # counts only; previewed employee data is not stored


class SyncStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class IntegrationConnection(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "integration_connections"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    credential_source: Mapped[str | None] = mapped_column(String(16))
    refresh_token_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    accounts_server: Mapped[str | None] = mapped_column(String(100))
    scopes: Mapped[str | None] = mapped_column(String(500))
    connected_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disconnected_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    oauth_state_hash: Mapped[str | None] = mapped_column(String(64))
    oauth_state_user: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    oauth_state_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IntegrationSyncLog(UUIDPrimaryKey, Base):
    __tablename__ = "integration_sync_logs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(64))


class IntegrationFieldMapping(UUIDPrimaryKey, Base):
    """Versioned mapping of Zoho field names to VerifyAI candidate fields (write-once rows)."""

    __tablename__ = "integration_field_mappings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    form_name: Mapped[str] = mapped_column(String(64), nullable=False)
    fields: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    date_format: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class IntegrationStatusMapping(UUIDPrimaryKey, Base):
    """Versioned mapping of BGV status values to Zoho field label names (write-once rows).

    Milestone 10: which fields of which Zoho People form receive the case ID, BGV status,
    review status and completed date. No Zoho field name is assumed; an administrator saves it.
    """

    __tablename__ = "integration_status_mappings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    form_name: Mapped[str] = mapped_column(String(64), nullable=False)
    fields: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    date_format: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class PushResult(StrEnum):
    SENT = "SENT"
    FAILED = "FAILED"


class IntegrationStatusPush(UUIDPrimaryKey, Base):
    """One attempt to send a case's BGV status to Zoho People (append-only).

    ``values`` holds only the synced status values (case ID, statuses, completed date) - never
    documents, OCR text, AI reasoning or evidence. ``values_sha256`` makes re-sends idempotent.
    """

    __tablename__ = "integration_status_pushes"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bgv_cases.id"), nullable=False
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_employee_id: Mapped[str] = mapped_column(String(100), nullable=False)
    external_record_id: Mapped[str | None] = mapped_column(String(64))
    mapping_version: Mapped[int] = mapped_column(Integer, nullable=False)
    values: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    values_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    zoho_code: Mapped[int | None] = mapped_column(Integer)
    sync_log_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("integration_sync_logs.id")
    )
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class IntegrationWebhookKey(UUIDPrimaryKey, Base):
    """The secret Zoho sends with each webhook (stored only as a SHA-256 digest)."""

    __tablename__ = "integration_webhook_keys"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebhookResult(StrEnum):
    CREATED = "CREATED"
    UPDATED = "UPDATED"
    UNCHANGED = "UNCHANGED"
    SKIPPED = "SKIPPED"  # needs HR (e.g. same email as an existing candidate) or not importable
    NOT_FOUND = "NOT_FOUND"  # Zoho has no such employee (any more)
    DUPLICATE = "DUPLICATE"  # the same event was already handled
    FAILED = "FAILED"  # Zoho or the configuration failed; Zoho can redo the webhook


class IntegrationWebhookEvent(UUIDPrimaryKey, Base):
    """One authenticated webhook request and what VerifyAI did with it (append-only).

    The request body is never stored: only the idempotency key, event type, Zoho employee ID
    and the result."""

    __tablename__ = "integration_webhook_events"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    webhook_key_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("integration_webhook_keys.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    key_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    event_type: Mapped[str | None] = mapped_column(String(64))
    external_employee_id: Mapped[str | None] = mapped_column(String(100))
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id")
    )
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    zoho_code: Mapped[int | None] = mapped_column(Integer)
    sync_log_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LinkMethod(StrEnum):
    CREATED = "CREATED"  # the candidate was created by a Zoho import
    LINKED_BY_EMAIL = "LINKED_BY_EMAIL"  # an existing candidate, linked after HR confirmed


class ImportResult(StrEnum):
    CREATED = "CREATED"
    LINKED = "LINKED"
    UPDATED = "UPDATED"
    UNCHANGED = "UNCHANGED"


class ExternalCandidateMapping(UUIDPrimaryKey, Timestamps, Base):
    """Link between an external employee (e.g. Zoho People) and a VerifyAI candidate.

    Unique per (organisation, provider, external employee ID) and per candidate: the guard
    that keeps imports from creating duplicate candidates.
    """

    __tablename__ = "external_candidate_mappings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_employee_id: Mapped[str] = mapped_column(String(100), nullable=False)
    external_record_id: Mapped[str | None] = mapped_column(String(64))
    link_method: Mapped[str] = mapped_column(String(24), nullable=False)
    last_result: Mapped[str] = mapped_column(String(16), nullable=False)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_synced_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    mapping_version: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
