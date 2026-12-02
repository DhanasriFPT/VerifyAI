"""Staff API for the Zoho People integration (Admin manages; Admin and Auditor read; HR and
Admin import employees and send a case's BGV status to Zoho).

The OAuth redirect lands on the web app page ``/integrations/zoho/callback`` (the session
cookie is SameSite=Strict, so it is not sent on Zoho's cross-site redirect). That page posts
``code``/``state`` here with the normal session and CSRF token.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import asdict
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.db.session import get_db
from verifyai.modules.identity.deps import client_ip, get_settings_dep, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations import employees, service
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations import status_sync as ss
from verifyai.modules.integrations import webhooks as wh
from verifyai.modules.integrations.zoho import ZohoClient


def commit_before_response(db: Session = Depends(get_db)) -> Iterator[None]:
    """Commit the request's session before the response is sent.

    FastAPI runs the teardown of request-scoped dependencies (get_db's commit) after the
    response has gone out, so a caller - Zoho in particular - could be told "done" for a change
    that is then not saved. Declared with scope="function", this teardown runs first, on the
    same (cached) session; when the endpoint raises, nothing is committed here."""
    yield
    db.commit()


COMMIT_FIRST = [Depends(commit_before_response, scope="function")]
router = APIRouter(prefix="/integrations/zoho", tags=["integrations"], dependencies=COMMIT_FIRST)

_read = require_permission(Permission.INTEGRATIONS_READ)
_manage = require_permission(Permission.INTEGRATIONS_MANAGE)
_import = require_permission(Permission.CANDIDATES_IMPORT)
_sync = require_permission(Permission.INTEGRATIONS_SYNC)
_DB = Depends(get_db)


class ConnectionOut(BaseModel):
    provider: str
    configured: bool
    missing_settings: list[str]
    environment_token_available: bool
    status: Literal["NOT_CONFIGURED", "NOT_CONNECTED", "CONNECTED", "ERROR"]
    credential_source: Literal["OAUTH", "ENVIRONMENT"] | None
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


class ConnectIn(BaseModel):
    method: Literal["oauth", "environment_token"] = "oauth"


class ConnectOut(BaseModel):
    authorization_url: str | None
    connection: ConnectionOut


class CallbackIn(BaseModel):
    state: str = Field(min_length=16, max_length=200)
    code: str | None = Field(default=None, max_length=1000)
    accounts_server: str | None = Field(default=None, max_length=200)
    error: str | None = Field(default=None, max_length=100)


class TestOut(BaseModel):
    ok: bool
    message: str
    checked_at: datetime
    connection: ConnectionOut


class SyncLogOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    triggered_by_name: str | None
    summary: dict[str, Any]
    error: str | None


def _client(request: Request, settings: Settings) -> ZohoClient:
    return ZohoClient(settings, transport=getattr(request.app.state, "zoho_transport", None))


def _cache(request: Request) -> service.TokenCache:
    cache: service.TokenCache = request.app.state.zoho_tokens
    return cache


def _out(v: service.ConnectionView) -> ConnectionOut:
    return ConnectionOut(**asdict(v))


@router.get("", response_model=ConnectionOut)
def get_connection(
    actor: Principal = Depends(_read),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> ConnectionOut:
    return _out(service.view(db, actor, settings))


@router.post("/connect", response_model=ConnectOut)
def connect(
    body: ConnectIn,
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> ConnectOut:
    client, ip = _client(request, settings), client_ip(request)
    if body.method == "environment_token":
        v = service.connect_with_environment_token(db, actor, settings, client, _cache(request), ip)
        return ConnectOut(authorization_url=None, connection=_out(v))
    url = service.start_oauth(db, actor, settings, client, ip)
    return ConnectOut(authorization_url=url, connection=_out(service.view(db, actor, settings)))


@router.post("/callback", response_model=ConnectionOut)
def oauth_callback(
    body: CallbackIn,
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> ConnectionOut:
    v = service.complete_oauth(
        db, actor, settings, _client(request, settings), _cache(request), client_ip(request),
        code=body.code, state=body.state, accounts_server=body.accounts_server, error=body.error,
    )  # fmt: skip
    return _out(v)


@router.post("/test", response_model=TestOut)
def test_connection(
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> TestOut:
    r = service.test_connection(
        db, actor, settings, _client(request, settings), _cache(request), client_ip(request)
    )
    return TestOut(
        ok=r.ok, message=r.message, checked_at=r.checked_at, connection=_out(r.connection)
    )


@router.post("/disconnect", response_model=ConnectionOut)
def disconnect(
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> ConnectionOut:
    v = service.disconnect(
        db, actor, settings, _client(request, settings), _cache(request), client_ip(request)
    )
    return _out(v)


@router.get("/history", response_model=list[SyncLogOut])
def sync_history(actor: Principal = Depends(_read), db: Session = _DB) -> list[SyncLogOut]:
    return [SyncLogOut(**asdict(s)) for s in service.history(db, actor)]


# --- Milestone 2: field mapping and employee preview ----------------------------------------


class TargetOut(BaseModel):
    key: str
    label: str
    required: bool
    help: str


class MappingOut(BaseModel):
    version_no: int | None
    form_name: str
    fields: dict[str, str]
    date_format: str
    date_formats: list[str]
    targets: list[TargetOut]
    updated_by_name: str | None
    updated_at: datetime | None


class MappingIn(BaseModel):
    fields: dict[str, str] = Field(max_length=len(m.TARGETS))
    date_format: str = Field(max_length=32)


class ExistingCandidateOut(BaseModel):
    id: uuid.UUID
    candidate_code: str
    match: Literal["ZOHO_ID", "EMAIL"]


class PreviewRowOut(BaseModel):
    zoho_record_id: str | None
    external_employee_id: str | None
    full_name: str | None
    email: str | None
    phone: str | None
    department: str | None
    designation: str | None
    joining_date: date | None
    location: str | None
    employment_status: str | None
    ready: bool
    action: Literal["CREATE", "UPDATE", "LINK", "BLOCKED"]
    issues: list[str]
    warnings: list[str]
    existing_candidate: ExistingCandidateOut | None


class PreviewIn(BaseModel):
    start: int = Field(default=1, ge=1, le=1_000_000)
    limit: int = Field(default=50, ge=1, le=200)
    search_by: Literal["employee_id", "email"] | None = None
    search: str | None = Field(default=None, min_length=1, max_length=200)


class ImportIn(PreviewIn):
    """The same page as the preview, plus the Zoho employee IDs HR selected on it."""

    employee_ids: list[str] = Field(min_length=1, max_length=200)
    confirm_email_links: bool = False

    @field_validator("employee_ids")
    @classmethod
    def _ids(cls, v: list[str]) -> list[str]:
        if any(not 0 < len(i.strip()) <= 100 for i in v):
            raise ValueError("Each Zoho employee ID must be 1-100 characters")
        return v


class ImportItemOut(BaseModel):
    external_employee_id: str
    full_name: str | None
    result: Literal["CREATED", "LINKED", "UPDATED", "UNCHANGED", "SKIPPED", "NOT_FOUND"]
    candidate: ExistingCandidateOut | None
    changed_fields: list[str]
    messages: list[str]


class ImportOut(BaseModel):
    items: list[ImportItemOut]
    summary: dict[str, int]
    mapping_version: int | None


class PreviewOut(BaseModel):
    items: list[PreviewRowOut]
    start: int
    limit: int
    next_start: int | None
    mapping_version: int | None
    missing_source_fields: list[str]
    summary: dict[str, int]
    note: str | None


def _mapping_out(v: employees.MappingView) -> MappingOut:
    return MappingOut(
        **asdict(v),
        date_formats=list(m.DATE_FORMATS),
        targets=[TargetOut(**asdict(t)) for t in m.TARGETS],
    )


@router.get("/field-mapping", response_model=MappingOut)
def get_field_mapping(actor: Principal = Depends(_read), db: Session = _DB) -> MappingOut:
    return _mapping_out(employees.current_mapping(db, actor.organization_id))


@router.put("/field-mapping", response_model=MappingOut)
def put_field_mapping(
    body: MappingIn,
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
) -> MappingOut:
    v = employees.update_mapping(
        db, actor, client_ip(request), fields=body.fields, date_format=body.date_format
    )
    return _mapping_out(v)


@router.post("/fields", response_model=list[str])
def list_zoho_fields(
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> list[str]:
    """Field names present in a small sample of Zoho employee records (names only)."""
    return employees.discover_fields(
        db, actor, settings, _client(request, settings), _cache(request), client_ip(request)
    )


@router.post("/employees/preview", response_model=PreviewOut)
def preview_employees(
    body: PreviewIn,
    request: Request,
    actor: Principal = Depends(_import),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> PreviewOut:
    """Read one page of Zoho employees and show how they would be imported. Nothing is stored."""
    v = employees.preview(
        db, actor, settings, _client(request, settings), _cache(request),
        request.app.state.zoho_preview_limiter, client_ip(request),
        start=body.start, limit=body.limit, search=_search(body),
    )  # fmt: skip
    return PreviewOut(**asdict(v))


@router.post("/employees/import", response_model=ImportOut)
def import_employees(
    body: ImportIn,
    request: Request,
    actor: Principal = Depends(_import),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> ImportOut:
    """Create, link or update candidates for the selected employees of one Zoho page.

    The page is read again from Zoho; candidate data sent by the browser is never used.
    """
    v = employees.import_employees(
        db, actor, settings, _client(request, settings), _cache(request),
        request.app.state.zoho_preview_limiter, client_ip(request),
        start=body.start, limit=body.limit, search=_search(body),
        employee_ids=body.employee_ids, confirm_email_links=body.confirm_email_links,
    )  # fmt: skip
    return ImportOut(**asdict(v))


# --- Milestone 10: BGV status sync to Zoho People -------------------------------------------


class StatusMappingOut(BaseModel):
    version_no: int | None
    form_name: str
    fields: dict[str, str]
    date_format: str
    date_formats: list[str]
    targets: list[TargetOut]
    result_type: str
    updated_by_name: str | None
    updated_at: datetime | None


class StatusMappingIn(BaseModel):
    fields: dict[str, str] = Field(max_length=len(ss.TARGETS))
    date_format: str = Field(max_length=32)


class ValueRowOut(BaseModel):
    key: str
    label: str
    zoho_field: str | None
    value: str


class PushOut(BaseModel):
    result: Literal["SENT", "FAILED"]
    at: datetime
    by_name: str | None
    values: dict[str, str]
    error: str | None


class CaseSyncOut(BaseModel):
    case_id: uuid.UUID
    case_reference: str
    external_employee_id: str | None
    state: Literal[
        "READY", "UP_TO_DATE", "NOT_LINKED", "CANCELLED", "SUPERSEDED", "NOT_CONNECTED",
        "SCOPE_MISSING", "MAPPING_REQUIRED",
    ]  # fmt: skip
    message: str
    can_sync: bool
    mapping_version: int | None
    values: list[ValueRowOut]
    last_push: PushOut | None


class CaseSyncIn(BaseModel):
    force: bool = False


class StatusRunIn(BaseModel):
    limit: int = Field(default=ss.DEFAULT_RUN_LIMIT, ge=1, le=200)


class RunItemOut(BaseModel):
    case_id: uuid.UUID
    case_reference: str
    result: Literal["SENT", "FAILED"]
    bgv_status: str | None
    review_status: str | None
    error: str | None


class StatusRunOut(BaseModel):
    summary: dict[str, int]
    items: list[RunItemOut]
    stopped_early: bool
    message: str


def _status_mapping_out(v: ss.StatusMappingView) -> StatusMappingOut:
    return StatusMappingOut(
        **asdict(v),
        date_formats=list(m.DATE_FORMATS),
        targets=[TargetOut(**asdict(t)) for t in ss.TARGETS],
        result_type=ss.RESULT_TYPE,
    )


def _case_sync_out(v: ss.CaseSyncView) -> CaseSyncOut:
    return CaseSyncOut.model_validate(asdict(v))


@router.get("/status-mapping", response_model=StatusMappingOut)
def get_status_mapping(actor: Principal = Depends(_read), db: Session = _DB) -> StatusMappingOut:
    return _status_mapping_out(ss.current_mapping(db, actor.organization_id))


@router.put("/status-mapping", response_model=StatusMappingOut)
def put_status_mapping(
    body: StatusMappingIn,
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
) -> StatusMappingOut:
    v = ss.update_mapping(
        db, actor, client_ip(request), fields=body.fields, date_format=body.date_format
    )
    return _status_mapping_out(v)


@router.post("/status-sync", response_model=StatusRunOut)
def sync_changed_statuses(
    body: StatusRunIn,
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> StatusRunOut:
    """Send the status of every Zoho-linked case that changed since it was last sent."""
    v = ss.sync_changed(
        db, actor, settings, _client(request, settings), _cache(request), client_ip(request),
        limit=body.limit,
    )  # fmt: skip
    return StatusRunOut.model_validate(asdict(v))


@router.get("/cases/{case_id}/status", response_model=CaseSyncOut)
def get_case_status_sync(
    case_id: uuid.UUID, actor: Principal = Depends(_sync), db: Session = _DB
) -> CaseSyncOut:
    """What VerifyAI would send to Zoho for this case, and the last attempt."""
    return _case_sync_out(ss.case_sync(db, actor, case_id))


@router.post("/cases/{case_id}/status/sync", response_model=CaseSyncOut)
def sync_case_status(
    case_id: uuid.UUID,
    body: CaseSyncIn,
    request: Request,
    actor: Principal = Depends(_sync),
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> CaseSyncOut:
    v = ss.sync_case(
        db, actor, settings, _client(request, settings), _cache(request),
        request.app.state.zoho_preview_limiter, client_ip(request), case_id, force=body.force,
    )  # fmt: skip
    return _case_sync_out(v)


def _search(body: PreviewIn) -> tuple[str, str] | None:
    if not (body.search_by and body.search):
        return None
    column = "EMPLOYEEID" if body.search_by == "employee_id" else "EMPLOYEEMAILALIAS"
    return column, body.search.strip()


# --- Milestone 11: Zoho People webhooks ------------------------------------------------------

WEBHOOK_PATH = "/integrations/zoho/webhook"
API_PREFIX = "/api/v1"  # as main.API_PREFIX (not imported: main imports this module)


class WebhookKeyOut(BaseModel):
    active: bool
    token_hint: str | None
    created_at: datetime | None
    created_by_name: str | None
    last_used_at: datetime | None
    header_name: str


class WebhookParamOut(BaseModel):
    name: str
    required: bool
    help: str


class WebhookSettingsOut(BaseModel):
    key: WebhookKeyOut
    path: str
    alias_path: str
    method: Literal["POST"]
    parameters: list[WebhookParamOut]


class IssuedWebhookKeyOut(BaseModel):
    token: str = Field(description="Shown once. Only its SHA-256 digest is stored.")
    key: WebhookKeyOut


class WebhookEventOut(BaseModel):
    id: uuid.UUID
    received_at: datetime
    event_type: str | None
    external_employee_id: str | None
    result: Literal[
        "CREATED", "UPDATED", "UNCHANGED", "SKIPPED", "NOT_FOUND", "DUPLICATE", "FAILED"
    ]
    candidate_id: uuid.UUID | None
    candidate_code: str | None
    error: str | None


WEBHOOK_PARAMS = [
    WebhookParamOut(name="employee_id", required=True,
                    help="The employee's Zoho employee ID (the Employee ID field placeholder)."),
    WebhookParamOut(name="event", required=False,
                    help="A label for the event, e.g. employee.updated."),
    WebhookParamOut(name="event_id", required=False,
                    help="A value unique to each change, e.g. the record's modified time. With "
                         "it, each change is handled exactly once."),
]  # fmt: skip


@router.get("/webhook-settings", response_model=WebhookSettingsOut)
def get_webhook_settings(
    actor: Principal = Depends(_read), db: Session = _DB
) -> WebhookSettingsOut:
    key = wh.key_view(db, actor.organization_id)
    return WebhookSettingsOut(
        key=WebhookKeyOut(**asdict(key)),
        path=f"{API_PREFIX}{WEBHOOK_PATH}",
        alias_path=f"/api{WEBHOOK_PATH}",
        method="POST",
        parameters=WEBHOOK_PARAMS,
    )


@router.post("/webhook-key", response_model=IssuedWebhookKeyOut)
def issue_webhook_key(
    request: Request, actor: Principal = Depends(_manage), db: Session = _DB
) -> IssuedWebhookKeyOut:
    """Create the webhook secret (revoking any earlier one). The secret is returned only here."""
    issued = wh.issue_key(db, actor, client_ip(request))
    return IssuedWebhookKeyOut(token=issued.token, key=WebhookKeyOut(**asdict(issued.key)))


@router.post("/webhook-key/revoke", response_model=WebhookKeyOut)
def revoke_webhook_key(
    request: Request, actor: Principal = Depends(_manage), db: Session = _DB
) -> WebhookKeyOut:
    return WebhookKeyOut(**asdict(wh.revoke_key(db, actor, client_ip(request))))


@router.get("/webhook-events", response_model=list[WebhookEventOut])
def list_webhook_events(
    actor: Principal = Depends(_read), db: Session = _DB
) -> list[WebhookEventOut]:
    return [WebhookEventOut(**asdict(e)) for e in wh.recent_events(db, actor.organization_id)]


# Public: Zoho calls this without a VerifyAI session. Allow-listed in main.PUBLIC_ROUTES;
# authenticated by the per-organisation secret header, rate-limited per IP, size-limited.
webhook_router = APIRouter(
    prefix="/integrations/zoho", tags=["integrations"], dependencies=COMMIT_FIRST
)


class WebhookAnswer(BaseModel):
    status: Literal["processed", "duplicate", "failed", "rejected"]
    result: str | None = None
    message: str | None = None


def _answer(status: int, body: WebhookAnswer) -> JSONResponse:
    return JSONResponse(status_code=status, content=body.model_dump())


@webhook_router.post("/webhook", response_model=WebhookAnswer)
async def zoho_webhook(
    request: Request,
    db: Session = _DB,
    settings: Settings = Depends(get_settings_dep),
) -> JSONResponse:
    """Receive a Zoho People webhook: validate, de-duplicate, re-read the employee from Zoho and
    create or update the candidate. Send the secret in the X-VerifyAI-Webhook-Token header."""
    ip = client_ip(request)
    limiter: SlidingWindowLimiter = request.app.state.zoho_webhook_limiter
    if not limiter.hit(ip or "unknown"):
        return _answer(429, WebhookAnswer(status="rejected", result="rate_limited"))
    limit = settings.zoho_webhook_max_body_bytes
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return _answer(413, WebhookAnswer(status="rejected", result="too_large"))
    body = await request.body()
    if len(body) > limit:
        return _answer(413, WebhookAnswer(status="rejected", result="too_large"))
    try:
        params = wh.parse_params(request.headers.get("content-type"), body)
        outcome = await run_in_threadpool(
            wh.receive, db, settings, _client(request, settings), _cache(request), ip,
            request.headers.get(wh.TOKEN_HEADER), params,
        )  # fmt: skip
    except wh.WebhookRejected as exc:
        return _answer(exc.status, WebhookAnswer(status="rejected", result=exc.code))
    status = (
        "duplicate" if outcome.result == "DUPLICATE"
        else "failed" if outcome.status >= 400
        else "processed"
    )  # fmt: skip
    return _answer(
        outcome.status, WebhookAnswer(status=status, result=outcome.result, message=outcome.message)
    )
