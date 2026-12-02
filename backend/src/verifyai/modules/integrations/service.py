"""Zoho People connection management (Milestone 1).

* Connect (OAuth): an administrator starts the consent flow; VerifyAI stores only a SHA-256
  hash of the one-time ``state``, bound to that administrator and valid for 10 minutes. The
  web app's callback page posts ``code``/``state`` back; the code is exchanged server-side and
  the refresh token is stored AES-GCM-encrypted (bound to the organisation and provider).
* Connect (environment): uses ``ZOHO_REFRESH_TOKEN`` from the server environment. It is
  validated by refreshing once and is never copied into the database.
* Access tokens live only in process memory (``TokenCache``) and are refreshed before expiry
  or after Zoho rejects one.
* Every action is audited without tokens, codes or Zoho response bodies. Connection tests are
  also written to the sync history.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import AppError, InvalidStateError, UnprocessableError
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.documents.storage import decode_key
from verifyai.modules.identity.models import User
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations.models import (
    ConnectionStatus,
    CredentialSource,
    IntegrationConnection,
    IntegrationSyncLog,
    Provider,
    SyncKind,
    SyncStatus,
)
from verifyai.modules.integrations.zoho import (
    ZohoClient,
    ZohoError,
    missing_settings,
    normalize_accounts_server,
)

STATE_TTL = timedelta(minutes=10)
REFRESH_MARGIN_SECONDS = 300
HISTORY_LIMIT = 50
PROVIDER = Provider.ZOHO_PEOPLE


# --- in-memory access-token cache --------------------------------------------------------


class TokenCache:
    """Process-local access tokens per organisation (never persisted, never logged)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[uuid.UUID, tuple[str, float]] = {}

    def get(self, org_id: uuid.UUID) -> str | None:
        with self._lock:
            item = self._tokens.get(org_id)
            if item and item[1] - REFRESH_MARGIN_SECONDS > time.monotonic():
                return item[0]
            return None

    def put(self, org_id: uuid.UUID, token: str, expires_in: int) -> None:
        with self._lock:
            self._tokens[org_id] = (token, time.monotonic() + max(60, expires_in))

    def drop(self, org_id: uuid.UUID) -> None:
        with self._lock:
            self._tokens.pop(org_id, None)


# --- encryption of the stored refresh token ----------------------------------------------


def _aad(org_id: uuid.UUID) -> bytes:
    return org_id.bytes + PROVIDER.value.encode()


def _key(settings: Settings) -> bytes:
    if settings.document_encryption_key is None:
        raise RuntimeError("VERIFYAI_DOCUMENT_ENCRYPTION_KEY is required to store Zoho tokens")
    return decode_key(settings.document_encryption_key.get_secret_value())


def seal_token(settings: Settings, org_id: uuid.UUID, token: str) -> bytes:
    key = _key(settings)
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, token.encode(), _aad(org_id))


def open_token(settings: Settings, org_id: uuid.UUID, sealed: bytes) -> str | None:
    key = _key(settings)
    try:
        return AESGCM(key).decrypt(sealed[:12], sealed[12:], _aad(org_id)).decode()
    except (InvalidTag, ValueError):
        return None


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


# --- views -------------------------------------------------------------------------------


@dataclass(frozen=True)
class ConnectionView:
    provider: str
    configured: bool
    missing_settings: list[str]
    environment_token_available: bool
    status: str  # NOT_CONFIGURED | NOT_CONNECTED | CONNECTED | ERROR
    credential_source: str | None
    accounts_server: str
    api_base_url: str
    redirect_uri: str | None
    scopes: str | None
    requested_scopes: str
    connected_by_name: str | None
    connected_at: datetime | None
    last_tested_at: datetime | None
    last_test_ok: bool | None
    last_error: str | None
    last_sync_at: datetime | None


@dataclass(frozen=True)
class SyncLogView:
    id: uuid.UUID
    kind: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    triggered_by_name: str | None
    summary: dict[str, Any]
    error: str | None


@dataclass(frozen=True)
class TestResult:
    ok: bool
    message: str
    checked_at: datetime
    connection: ConnectionView


def _connection(
    db: Session, org_id: uuid.UUID, *, lock: bool = False
) -> IntegrationConnection | None:
    stmt = select(IntegrationConnection).where(
        IntegrationConnection.organization_id == org_id,
        IntegrationConnection.provider == PROVIDER.value,
    )
    if lock:
        stmt = stmt.with_for_update()
    return db.execute(stmt).scalar_one_or_none()


def _get_or_create(db: Session, org_id: uuid.UUID) -> IntegrationConnection:
    conn = _connection(db, org_id, lock=True)
    if conn is None:
        conn = IntegrationConnection(
            organization_id=org_id,
            provider=PROVIDER.value,
            status=ConnectionStatus.DISCONNECTED.value,
        )
        db.add(conn)
        db.flush()
    return conn


def _name(db: Session, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    return db.execute(select(User.full_name).where(User.id == user_id)).scalar_one_or_none()


def _error_text(code: str | None) -> str | None:
    return ZohoError(code).message if code else None


def view(db: Session, actor: Principal, settings: Settings) -> ConnectionView:
    missing = missing_settings(settings)
    conn = _connection(db, actor.organization_id)
    if missing:
        status = "NOT_CONFIGURED"
    elif conn is None or conn.status == ConnectionStatus.DISCONNECTED.value:
        status = "NOT_CONNECTED"
    else:
        status = conn.status
    connected = conn is not None and conn.status != ConnectionStatus.DISCONNECTED.value
    env_token = settings.zoho_refresh_token is not None and bool(
        settings.zoho_refresh_token.get_secret_value()
    )
    return ConnectionView(
        provider=PROVIDER.value,
        configured=not missing,
        missing_settings=missing,
        environment_token_available=env_token,
        status=status,
        credential_source=conn.credential_source if connected and conn else None,
        accounts_server=(
            conn.accounts_server if connected and conn and conn.accounts_server else None
        )
        or normalize_accounts_server(settings.zoho_accounts_url)
        or settings.zoho_accounts_url,
        api_base_url=settings.zoho_api_base_url,
        redirect_uri=settings.zoho_redirect_uri,
        scopes=conn.scopes if connected and conn else None,
        requested_scopes=settings.zoho_scopes,
        connected_by_name=_name(db, conn.connected_by) if connected and conn else None,
        connected_at=conn.connected_at if connected and conn else None,
        last_tested_at=conn.last_tested_at if conn else None,
        last_test_ok=conn.last_test_ok if conn else None,
        last_error=_error_text(conn.last_error_code) if conn else None,
        last_sync_at=conn.last_sync_at if conn else None,
    )


def history(db: Session, actor: Principal) -> list[SyncLogView]:
    rows = (
        db.execute(
            select(IntegrationSyncLog)
            .where(
                IntegrationSyncLog.organization_id == actor.organization_id,
                IntegrationSyncLog.provider == PROVIDER.value,
            )
            .order_by(IntegrationSyncLog.started_at.desc())
            .limit(HISTORY_LIMIT)
        )
        .scalars()
        .all()
    )
    names = (
        dict(
            db.execute(
                select(User.id, User.full_name).where(
                    User.id.in_({r.triggered_by for r in rows if r.triggered_by})
                )
            ).all()
        )
        if rows
        else {}
    )
    return [
        SyncLogView(
            id=r.id,
            kind=r.kind,
            status=r.status,
            started_at=r.started_at,
            finished_at=r.finished_at,
            triggered_by_name=names.get(r.triggered_by) if r.triggered_by else None,
            summary=dict(r.summary or {}),
            error=_error_text(r.error_code),
        )
        for r in rows
    ]


# --- audit -------------------------------------------------------------------------------


def _audit(
    db: Session,
    actor: Principal,
    action: AuditAction,
    ip: str | None,
    details: dict[str, Any],
    outcome: AuditOutcome = AuditOutcome.SUCCESS,
    entity_id: uuid.UUID | None = None,
) -> None:
    audit.record(
        db,
        AuditEvent(
            action=action,
            outcome=outcome,
            actor_type=ActorType.USER,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="integration_connection",
            entity_id=str(entity_id) if entity_id else None,
            ip_address=ip,
            details={"provider": PROVIDER.value, **details},
        ),
    )


def _fail(
    db: Session,
    actor: Principal,
    action: AuditAction,
    ip: str | None,
    err: ZohoError,
    entity_id: uuid.UUID | None,
    status_code: type[AppError] = UnprocessableError,
) -> NoReturn:
    _audit(
        db,
        actor,
        action,
        ip,
        {"error": err.code, "zoho_code": err.zoho_code},
        AuditOutcome.FAILURE,
        entity_id,
    )
    db.commit()  # keep the failure record although the request fails
    raise status_code(err.message, extra={"reason": err.code})


# --- connect -----------------------------------------------------------------------------


def start_oauth(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, ip: str | None
) -> str:
    if missing_settings(settings):
        _fail(
            db,
            actor,
            AuditAction.INTEGRATION_CONNECT_STARTED,
            ip,
            ZohoError("not_configured"),
            None,
        )
    state = secrets.token_urlsafe(32)
    url = client.authorize_url(state)
    conn = _get_or_create(db, actor.organization_id)
    conn.oauth_state_hash = _hash(state)
    conn.oauth_state_user = actor.user_id
    conn.oauth_state_expires_at = _now() + STATE_TTL
    _audit(
        db,
        actor,
        AuditAction.INTEGRATION_CONNECT_STARTED,
        ip,
        {"credential_source": CredentialSource.OAUTH.value, "scopes": settings.zoho_scopes},
        entity_id=conn.id,
    )
    return url


def complete_oauth(
    db: Session,
    actor: Principal,
    settings: Settings,
    client: ZohoClient,
    cache: TokenCache,
    ip: str | None,
    *,
    code: str | None,
    state: str,
    accounts_server: str | None,
    error: str | None = None,
) -> ConnectionView:
    conn = _get_or_create(db, actor.organization_id)
    valid = (
        conn.oauth_state_hash is not None
        and hmac.compare_digest(conn.oauth_state_hash, _hash(state))
        and conn.oauth_state_user == actor.user_id
        and conn.oauth_state_expires_at is not None
        and conn.oauth_state_expires_at > _now()
    )
    # The state is single use, whatever happens next.
    conn.oauth_state_hash = conn.oauth_state_user = conn.oauth_state_expires_at = None
    action = AuditAction.INTEGRATION_CONNECTED
    if not valid:
        _fail(db, actor, action, ip, ZohoError("invalid_state"), conn.id)
    if error:
        _fail(
            db,
            actor,
            action,
            ip,
            ZohoError("access_denied" if error == "access_denied" else "invalid_code"),
            conn.id,
        )
    if not code:
        _fail(db, actor, action, ip, ZohoError("invalid_code"), conn.id)
    server = (
        normalize_accounts_server(accounts_server)
        if accounts_server
        else client.default_accounts_server()
    )
    if server is None:
        _fail(db, actor, action, ip, ZohoError("invalid_accounts_server"), conn.id)
    assert server is not None and code is not None
    try:
        tokens = client.exchange_code(code, server)
    except ZohoError as err:
        _fail(db, actor, action, ip, err, conn.id)
    if not tokens.refresh_token:
        _fail(db, actor, action, ip, ZohoError("no_refresh_token"), conn.id)
    assert tokens.refresh_token is not None
    _mark_connected(conn, actor, settings, CredentialSource.OAUTH, server)
    conn.refresh_token_ciphertext = seal_token(
        settings, actor.organization_id, tokens.refresh_token
    )
    cache.put(actor.organization_id, tokens.access_token, tokens.expires_in)
    _audit(
        db,
        actor,
        action,
        ip,
        {
            "credential_source": CredentialSource.OAUTH.value,
            "accounts_server": server,
            "scopes": settings.zoho_scopes,
        },
        entity_id=conn.id,
    )
    db.flush()
    return view(db, actor, settings)


def connect_with_environment_token(
    db: Session,
    actor: Principal,
    settings: Settings,
    client: ZohoClient,
    cache: TokenCache,
    ip: str | None,
) -> ConnectionView:
    conn = _get_or_create(db, actor.organization_id)
    action = AuditAction.INTEGRATION_CONNECTED
    if missing_settings(settings):
        _fail(db, actor, action, ip, ZohoError("not_configured"), conn.id)
    token = settings.zoho_refresh_token.get_secret_value() if settings.zoho_refresh_token else ""
    if not token:
        _fail(db, actor, action, ip, ZohoError("env_token_missing"), conn.id)
    server = client.default_accounts_server()
    try:
        tokens = client.refresh(token, server)
    except ZohoError as err:
        _fail(db, actor, action, ip, err, conn.id)
    _mark_connected(conn, actor, settings, CredentialSource.ENVIRONMENT, server)
    conn.refresh_token_ciphertext = None
    cache.put(actor.organization_id, tokens.access_token, tokens.expires_in)
    _audit(
        db,
        actor,
        action,
        ip,
        {
            "credential_source": CredentialSource.ENVIRONMENT.value,
            "accounts_server": server,
            "scopes": settings.zoho_scopes,
        },
        entity_id=conn.id,
    )
    db.flush()
    return view(db, actor, settings)


def _mark_connected(
    conn: IntegrationConnection,
    actor: Principal,
    settings: Settings,
    source: CredentialSource,
    server: str,
) -> None:
    conn.status = ConnectionStatus.CONNECTED.value
    conn.credential_source = source.value
    conn.accounts_server = server
    conn.scopes = settings.zoho_scopes
    conn.connected_by = actor.user_id
    conn.connected_at = _now()
    conn.disconnected_by = conn.disconnected_at = None
    conn.last_error_code = None


# --- access tokens -----------------------------------------------------------------------


def _refresh_token(settings: Settings, conn: IntegrationConnection) -> str | None:
    if conn.credential_source == CredentialSource.ENVIRONMENT.value:
        secret = settings.zoho_refresh_token
        return secret.get_secret_value() or None if secret else None
    if conn.refresh_token_ciphertext:
        return open_token(settings, conn.organization_id, conn.refresh_token_ciphertext)
    return None


def access_token(
    settings: Settings,
    client: ZohoClient,
    cache: TokenCache,
    conn: IntegrationConnection,
    *,
    force_refresh: bool = False,
) -> str:
    """A valid access token for the connection (refreshing it when needed). Marks the
    connection ERROR when Zoho no longer accepts the refresh token."""
    if conn.status == ConnectionStatus.DISCONNECTED.value:
        raise ZohoError("not_connected")
    if not force_refresh and (cached := cache.get(conn.organization_id)):
        return cached
    refresh = _refresh_token(settings, conn)
    if not refresh:
        conn.status, conn.last_error_code = ConnectionStatus.ERROR.value, "reconnect_required"
        raise ZohoError("reconnect_required")
    try:
        tokens = client.refresh(refresh, conn.accounts_server or client.default_accounts_server())
    except ZohoError as err:
        if err.code in ("invalid_code", "invalid_client"):
            conn.status, conn.last_error_code = (
                ConnectionStatus.ERROR.value,
                ("reconnect_required" if err.code == "invalid_code" else err.code),
            )
            cache.drop(conn.organization_id)
            raise ZohoError(conn.last_error_code) from None
        raise
    cache.put(conn.organization_id, tokens.access_token, tokens.expires_in)
    return tokens.access_token


def call_with_token[T](
    settings: Settings,
    client: ZohoClient,
    cache: TokenCache,
    conn: IntegrationConnection,
    fn: Callable[[str], T],
) -> T:
    """Run ``fn(access_token)``; on an expired/rejected token refresh once and retry."""
    token = access_token(settings, client, cache, conn)
    try:
        return fn(token)
    except ZohoError as err:
        if err.code != "unauthorized":
            raise
    cache.drop(conn.organization_id)
    token = access_token(settings, client, cache, conn, force_refresh=True)
    return fn(token)


# --- test and disconnect -----------------------------------------------------------------


def test_connection(
    db: Session,
    actor: Principal,
    settings: Settings,
    client: ZohoClient,
    cache: TokenCache,
    ip: str | None,
) -> TestResult:
    conn = _connection(db, actor.organization_id, lock=True)
    if conn is None or conn.status == ConnectionStatus.DISCONNECTED.value:
        raise InvalidStateError(
            ZohoError("not_connected").message, extra={"reason": "not_connected"}
        )
    log = IntegrationSyncLog(
        organization_id=actor.organization_id,
        provider=PROVIDER.value,
        kind=SyncKind.CONNECTION_TEST.value,
        status=SyncStatus.RUNNING.value,
        triggered_by=actor.user_id,
        summary={},
    )
    db.add(log)
    db.flush()
    now = _now()
    error: ZohoError | None = None
    try:
        records: list[Any] = call_with_token(
            settings, client, cache, conn, lambda t: client.get_records(t, limit=1)
        )
        summary = {"records_read": len(records)}
    except ZohoError as err:
        error, summary = err, {}
    ok = error is None
    log.status = SyncStatus.SUCCEEDED.value if ok else SyncStatus.FAILED.value
    log.finished_at = _now()
    log.summary = summary
    log.error_code = error.code if error else None
    conn.last_tested_at, conn.last_test_ok = now, ok
    if ok:
        conn.last_error_code = None
        if conn.status == ConnectionStatus.ERROR.value:
            conn.status = ConnectionStatus.CONNECTED.value
    else:
        assert error is not None
        conn.last_error_code = error.code
    _audit(
        db,
        actor,
        AuditAction.INTEGRATION_TESTED,
        ip,
        {
            "ok": ok,
            "error": error.code if error else None,
            "zoho_code": error.zoho_code if error else None,
        },
        AuditOutcome.SUCCESS if ok else AuditOutcome.FAILURE,
        conn.id,
    )
    db.flush()
    message = (
        error.message
        if error is not None
        else "Connected. VerifyAI can read employee records from Zoho People."
    )
    return TestResult(ok=ok, message=message, checked_at=now, connection=view(db, actor, settings))


def disconnect(
    db: Session,
    actor: Principal,
    settings: Settings,
    client: ZohoClient,
    cache: TokenCache,
    ip: str | None,
) -> ConnectionView:
    conn = _connection(db, actor.organization_id, lock=True)
    if conn is None or conn.status == ConnectionStatus.DISCONNECTED.value:
        raise InvalidStateError(
            ZohoError("not_connected").message, extra={"reason": "not_connected"}
        )
    revoked: bool | None = None
    if conn.credential_source == CredentialSource.OAUTH.value and conn.refresh_token_ciphertext:
        token = open_token(settings, conn.organization_id, conn.refresh_token_ciphertext)
        if token and conn.accounts_server:
            revoked = client.revoke(token, conn.accounts_server)
    source = conn.credential_source
    conn.status = ConnectionStatus.DISCONNECTED.value
    conn.refresh_token_ciphertext = None
    conn.credential_source = None
    conn.disconnected_by, conn.disconnected_at = actor.user_id, _now()
    conn.last_error_code = None
    conn.oauth_state_hash = conn.oauth_state_user = conn.oauth_state_expires_at = None
    cache.drop(actor.organization_id)
    _audit(
        db,
        actor,
        AuditAction.INTEGRATION_DISCONNECTED,
        ip,
        {"credential_source": source, "revoked_at_zoho": revoked},
        entity_id=conn.id,
    )
    db.flush()
    return view(db, actor, settings)
