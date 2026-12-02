"""Zoho People webhooks (Milestone 11): Receive -> Validate -> Duplicate check -> Find employee
-> Create/Update candidate -> Audit.

Zoho People webhooks are configured by an administrator in Zoho (Settings -> Automation ->
Webhooks, tied to a workflow on the Employee form). Zoho documents no request signing, but does
support custom HTTP headers, so:

* **Validate.** Each organisation issues a random secret in VerifyAI and adds it to the Zoho
  webhook as the ``X-VerifyAI-Webhook-Token`` header. VerifyAI stores only its SHA-256 digest
  and resolves it to the organisation with a narrow SECURITY DEFINER lookup. Requests are also
  limited per source IP and in size. The secret is never accepted in the URL.
* **Duplicate check (idempotent).** If the webhook sends an ``event_id`` parameter, an event is
  handled at most once, ever. Without one, an identical request within ten minutes is a
  duplicate. A per-key database lock stops two copies of one event racing each other.
* **Find employee.** Only the ``employee_id`` parameter is used. The employee is read again
  from the Zoho People API; any other data in the request is ignored, never trusted.
* **Create/update candidate.** The Milestone 3 import, unchanged: linked employees are updated,
  new ones become candidates, and a candidate with the same email is never linked without HR's
  confirmation. Nothing creates a duplicate candidate.
* **Audit.** Every authenticated request is kept (result, idempotency key, event type, Zoho
  employee ID - never the body) and audited as a SYSTEM action. Request bodies, the secret and
  tokens are never logged.

HTTP answers: 2xx when the event was handled (including duplicates and unknown employees), and
an error status when VerifyAI could not process it, so the request appears in Zoho's list of
failed webhooks where an administrator can redo it.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import InvalidStateError
from verifyai.core.security import token_digest
from verifyai.db.session import set_tenant_context
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.cases.models import Candidate
from verifyai.modules.identity.models import User
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations import employees as emp
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations.models import (
    ConnectionStatus,
    IntegrationSyncLog,
    IntegrationWebhookEvent,
    IntegrationWebhookKey,
    SyncKind,
    SyncStatus,
    WebhookResult,
)
from verifyai.modules.integrations.service import (
    PROVIDER,
    TokenCache,
    _audit,
    _connection,
    call_with_token,
)
from verifyai.modules.integrations.zoho import ZohoClient, ZohoError

TOKEN_HEADER = "X-VerifyAI-Webhook-Token"  # noqa: S105 - a header name, not a secret
TOKEN_PREFIX = "zwh_"  # noqa: S105 - the public prefix of every secret
DEDUP_WINDOW = timedelta(minutes=10)
EVENTS_LIMIT = 50
EVENT_TYPE = re.compile(r"[A-Za-z0-9_.:\-]{1,64}")
MAX_PARAMS = 30
MAX_VALUE = 500

ERROR_MESSAGES = {
    "invalid_payload": "The webhook must send an employee_id parameter (the Zoho employee ID).",
    "mapping_required": "An administrator must save the Zoho field mapping in VerifyAI first.",
}


class WebhookRejected(Exception):  # noqa: N818 - a refusal, not a program error
    """The request is refused before anything is stored (bad secret, body or rate)."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


# --- secret management (administrators) ---------------------------------------------------


@dataclass(frozen=True)
class KeyView:
    active: bool
    token_hint: str | None
    created_at: datetime | None
    created_by_name: str | None
    last_used_at: datetime | None
    header_name: str = TOKEN_HEADER


@dataclass(frozen=True)
class IssuedKey:
    token: str  # shown once; only its digest is stored
    key: KeyView


def _active_key(db: Session, org_id: uuid.UUID) -> IntegrationWebhookKey | None:
    return db.execute(
        select(IntegrationWebhookKey).where(
            IntegrationWebhookKey.organization_id == org_id,
            IntegrationWebhookKey.provider == PROVIDER.value,
            IntegrationWebhookKey.revoked_at.is_(None),
        )
    ).scalar_one_or_none()


def key_view(db: Session, org_id: uuid.UUID) -> KeyView:
    k = _active_key(db, org_id)
    if k is None:
        return KeyView(False, None, None, None, None)
    name = db.execute(select(User.full_name).where(User.id == k.created_by)).scalar_one_or_none()
    return KeyView(True, k.token_hint, k.created_at, name, k.last_used_at)


def issue_key(db: Session, actor: Principal, ip: str | None) -> IssuedKey:
    """Create the organisation's webhook secret, revoking any previous one (rotation)."""
    conn = _connection(db, actor.organization_id, lock=True)  # serialise rotations
    old = _active_key(db, actor.organization_id)
    now = datetime.now(UTC)
    if old is not None:
        old.revoked_at, old.revoked_by = now, actor.user_id
        db.flush()  # the partial unique index allows one active secret
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    db.add(
        IntegrationWebhookKey(
            organization_id=actor.organization_id,
            provider=PROVIDER.value,
            token_hash=token_digest(token),
            token_hint=token[-4:],
            created_by=actor.user_id,
        )
    )
    db.flush()
    _audit(db, actor, AuditAction.INTEGRATION_WEBHOOK_KEY_ISSUED, ip,
           {"rotated": old is not None}, entity_id=conn.id if conn else None)  # fmt: skip
    return IssuedKey(token, key_view(db, actor.organization_id))


def revoke_key(db: Session, actor: Principal, ip: str | None) -> KeyView:
    conn = _connection(db, actor.organization_id, lock=True)
    k = _active_key(db, actor.organization_id)
    if k is None:
        raise InvalidStateError("No webhook secret is active.", extra={"reason": "no_webhook_key"})
    k.revoked_at, k.revoked_by = datetime.now(UTC), actor.user_id
    db.flush()
    _audit(db, actor, AuditAction.INTEGRATION_WEBHOOK_KEY_REVOKED, ip, {},
           entity_id=conn.id if conn else None)  # fmt: skip
    return key_view(db, actor.organization_id)


@dataclass(frozen=True)
class EventView:
    id: uuid.UUID
    received_at: datetime
    event_type: str | None
    external_employee_id: str | None
    result: str
    candidate_id: uuid.UUID | None
    candidate_code: str | None
    error: str | None


def recent_events(db: Session, org_id: uuid.UUID) -> list[EventView]:
    rows = db.execute(
        select(IntegrationWebhookEvent, Candidate.candidate_code)
        .outerjoin(Candidate, Candidate.id == IntegrationWebhookEvent.candidate_id)
        .where(IntegrationWebhookEvent.organization_id == org_id)
        .order_by(IntegrationWebhookEvent.created_at.desc())
        .limit(EVENTS_LIMIT)
    ).all()
    return [
        EventView(
            e.id,
            e.created_at,
            e.event_type,
            e.external_employee_id,
            e.result,
            e.candidate_id,
            code,
            _error_text(e.error_code, e.zoho_code),
        )
        for e, code in rows
    ]


def _error_text(code: str | None, zoho_code: int | None = None) -> str | None:
    if not code:
        return None
    if code in ERROR_MESSAGES:
        return ERROR_MESSAGES[code]
    return ZohoError(code, zoho_code).message


# --- receiving ---------------------------------------------------------------------------


def parse_params(content_type: str | None, body: bytes) -> dict[str, str]:
    """Flat name -> value parameters from a JSON object or a form-encoded body."""
    kind = (content_type or "").split(";")[0].strip().lower()
    try:
        raw = body.decode("utf-8")
    except UnicodeDecodeError:
        raise WebhookRejected(400, "invalid_body") from None
    pairs: dict[str, Any]
    if kind == "application/json":
        try:
            pairs = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise WebhookRejected(400, "invalid_body") from None
        if not isinstance(pairs, dict):
            raise WebhookRejected(400, "invalid_body")
    elif kind in ("application/x-www-form-urlencoded", ""):
        pairs = {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}
    else:
        raise WebhookRejected(415, "unsupported_media_type")
    if len(pairs) > MAX_PARAMS:
        raise WebhookRejected(400, "invalid_body")
    out: dict[str, str] = {}
    for k, v in pairs.items():
        if isinstance(v, bool) or not isinstance(v, str | int | float):
            continue  # nested or empty values are not used
        value = str(v).strip()
        if "\x00" in value or "\x00" in str(k):
            raise WebhookRejected(400, "invalid_body")
        out[str(k)[:64]] = value[:MAX_VALUE]
    return out


def authenticate(db: Session, token: str | None) -> tuple[uuid.UUID, uuid.UUID]:
    """(webhook key id, organisation id) for a valid secret; WebhookRejected(401) otherwise."""
    if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 200:
        raise WebhookRejected(401, "invalid_token")
    row = db.execute(
        text("SELECT * FROM zoho_webhook_lookup(:digest)"), {"digest": token_digest(token)}
    ).one_or_none()
    if row is None or row.revoked_at is not None or row.org_status != "ACTIVE":
        raise WebhookRejected(401, "invalid_token")
    return row.key_id, row.organization_id


@dataclass(frozen=True)
class Outcome:
    status: int
    result: str
    message: str
    candidate_code: str | None = None


def _idempotency(params: dict[str, str]) -> tuple[str, str]:
    event_id = params.get("event_id", "")
    if event_id:
        return hashlib.sha256(f"event_id\0{event_id}".encode()).hexdigest(), "EVENT_ID"
    raw = json.dumps(params, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"payload\0{raw}".encode()).hexdigest(), "PAYLOAD"


def _earlier(
    db: Session, org_id: uuid.UUID, key: str, kind: str, now: datetime
) -> IntegrationWebhookEvent | None:
    stmt = select(IntegrationWebhookEvent).where(
        IntegrationWebhookEvent.organization_id == org_id,
        IntegrationWebhookEvent.idempotency_key == key,
        IntegrationWebhookEvent.result.not_in(
            [WebhookResult.FAILED.value, WebhookResult.DUPLICATE.value]
        ),
    )
    if kind == "PAYLOAD":
        stmt = stmt.where(IntegrationWebhookEvent.created_at >= now - DEDUP_WINDOW)
    return db.execute(
        stmt.order_by(IntegrationWebhookEvent.created_at.desc()).limit(1)
    ).scalar_one_or_none()


def receive(
    db: Session, settings: Settings, client: ZohoClient, cache: TokenCache, ip: str | None,
    token: str | None, params: dict[str, str],
) -> Outcome:  # fmt: skip
    key_id, org_id = authenticate(db, token)
    set_tenant_context(db, org_id, None)
    now = datetime.now(UTC)
    employee_id = params.get("employee_id", "")
    event = params.get("event", "")
    event_type = event if EVENT_TYPE.fullmatch(event) else None
    idem, kind = _idempotency(params)
    # One handler per event at a time: a second copy waits, then sees the first as a duplicate.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"verifyai.zoho_webhook:{org_id}:{idem}"},
    )
    key = db.get(IntegrationWebhookKey, key_id)
    if key is not None:
        key.last_used_at = now

    def record(result: WebhookResult, **extra: Any) -> IntegrationWebhookEvent:
        ev = IntegrationWebhookEvent(
            organization_id=org_id, provider=PROVIDER.value, webhook_key_id=key_id,
            idempotency_key=idem, key_kind=kind, event_type=event_type,
            external_employee_id=employee_id[:100] or None, result=result.value, **extra,
        )  # fmt: skip
        db.add(ev)
        db.flush()
        _system_audit(db, org_id, ip, ev, extra.get("error_code"))
        return ev

    earlier = _earlier(db, org_id, idem, kind, now)
    if earlier is not None:
        record(WebhookResult.DUPLICATE, duplicate_of=earlier.id, candidate_id=earlier.candidate_id)
        return Outcome(200, WebhookResult.DUPLICATE.value, "Already handled; nothing changed.")

    log = IntegrationSyncLog(
        organization_id=org_id, provider=PROVIDER.value, kind=SyncKind.WEBHOOK.value,
        status=SyncStatus.RUNNING.value, triggered_by=None, summary={},
    )  # fmt: skip
    db.add(log)
    db.flush()

    def finish(result: WebhookResult, status: int, message: str, *, error: ZohoError | None = None,
               error_code: str | None = None, candidate_id: uuid.UUID | None = None,
               candidate_code: str | None = None) -> Outcome:  # fmt: skip
        code = error.code if error else error_code
        log.status = (SyncStatus.FAILED if result is WebhookResult.FAILED
                      else SyncStatus.SUCCEEDED).value  # fmt: skip
        log.finished_at, log.summary, log.error_code = datetime.now(UTC), {result.lower(): 1}, code
        record(result, candidate_id=candidate_id, error_code=code,
               zoho_code=error.zoho_code if error else None, sync_log_id=log.id)  # fmt: skip
        return Outcome(status, result.value, message, candidate_code)

    if not 0 < len(employee_id) <= 100:
        return finish(WebhookResult.FAILED, 422, ERROR_MESSAGES["invalid_payload"],
                      error_code="invalid_payload")  # fmt: skip
    conn = _connection(db, org_id, lock=True)  # imports in one organisation run one at a time
    if conn is None or conn.status != ConnectionStatus.CONNECTED.value:
        err = ZohoError("not_connected" if conn is None or conn.status ==
                        ConnectionStatus.DISCONNECTED.value else "reconnect_required")  # fmt: skip
        return finish(WebhookResult.FAILED, 503, err.message, error=err)
    mp = emp.current_mapping(db, org_id)
    if mp.version_no is None:
        return finish(WebhookResult.FAILED, 409, ERROR_MESSAGES["mapping_required"],
                      error_code="mapping_required")  # fmt: skip

    # Find the employee: read it from Zoho; the request's own data is never used.
    try:
        page = call_with_token(settings, client, cache, conn, lambda t: client.get_records(
            t, form=mp.form_name, limit=5, search=("EMPLOYEEID", employee_id)))  # fmt: skip
    except ZohoError as err:
        if err.code == "zoho_error":  # Zoho answers "no such employee" with an error status
            return finish(WebhookResult.NOT_FOUND, 200, "Zoho People has no such employee.")
        return finish(WebhookResult.FAILED, 503, err.message, error=err)
    mapped = [
        e
        for rid, row in m.flatten_records(page)
        if (e := m.map_record(rid, row, mp.fields, mp.date_format)).external_employee_id
        == employee_id
    ]
    if not mapped:
        return finish(WebhookResult.NOT_FOUND, 200, "Zoho People has no such employee.")

    # Create or update the candidate with the Milestone 3 import (no duplicates).
    planned = emp._plan(db, mapped[:1])[0]
    item = emp._import_item(db, emp.SystemActor(org_id), ip, mp, planned, now,
                            confirm_email_links=False)  # fmt: skip
    candidate_id = item.candidate.id if item.candidate else None
    code = item.candidate.candidate_code if item.candidate else None
    if item.result in (emp.ItemResult.CREATED.value, emp.ItemResult.UPDATED.value,
                       emp.ItemResult.UNCHANGED.value):  # fmt: skip
        conn.last_sync_at = datetime.now(UTC)
        return finish(WebhookResult(item.result), 200, f"Candidate {item.result.lower()}.",
                      candidate_id=candidate_id, candidate_code=code)  # fmt: skip
    # Needs a person: e.g. same email as an existing candidate (HR confirms the link).
    reason = "; ".join(item.messages) or "This employee needs HR to import it."
    return finish(WebhookResult.SKIPPED, 200, reason,
                  candidate_id=planned.candidate.id if planned.candidate else None)  # fmt: skip


def _system_audit(
    db: Session, org_id: uuid.UUID, ip: str | None, ev: IntegrationWebhookEvent,
    error_code: str | None,
) -> None:  # fmt: skip
    failed = ev.result == WebhookResult.FAILED.value
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.INTEGRATION_WEBHOOK_RECEIVED,
            outcome=AuditOutcome.FAILURE if failed else AuditOutcome.SUCCESS,
            actor_type=ActorType.SYSTEM,
            organization_id=org_id,
            entity_type="integration_webhook_event",
            entity_id=str(ev.id),
            ip_address=ip,
            # Codes only: never the request body, the employee's data or the secret.
            details={
                "provider": PROVIDER.value,
                "event_type": ev.event_type,
                "result": ev.result,
                "key_kind": ev.key_kind,
                "candidate_id": str(ev.candidate_id) if ev.candidate_id else None,
                "error": error_code,
            },
        ),
    )
