"""Zoho People status sync (Milestone 10): send a case's preliminary BGV status to Zoho.

What is sent - and nothing else: the BGV case ID, the BGV status, the review status, the date
an analyst approved the preliminary report and, if mapped, the fixed text "AI-Assisted
Preliminary BGV Result". Documents, OCR text, extracted values, AI reasoning, discrepancy
details and evidence are never sent.

* Where: the employee's own record in the Zoho People employee form (the record the employee
  was imported from), into fields an administrator names. No Zoho field name is assumed.
* Statuses: VerifyAI keeps its three preliminary outcomes. The six status labels below exist
  only for Zoho and are derived from the case status and the approved report.
* Idempotent: each attempt is stored with a hash of the values it sent. A case whose values
  are unchanged since its last successful send is not sent again (unless HR forces a resend).
* Only the candidate's most recent case that is not cancelled is synced, so an older case can
  never overwrite a newer one in Zoho.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import NoReturn

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import (
    InvalidStateError,
    NotFoundError,
    TooManyRequestsError,
    UnprocessableError,
)
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.cases.domain import CaseStatus, PreliminaryOutcome
from verifyai.modules.cases.models import BgvCase
from verifyai.modules.discrepancies.review import latest_run, review_counts
from verifyai.modules.discrepancies.review_models import ReportApproval
from verifyai.modules.identity.models import User
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations.employees import TOO_MANY, _start_log
from verifyai.modules.integrations.models import (
    ConnectionStatus,
    ExternalCandidateMapping,
    IntegrationConnection,
    IntegrationStatusMapping,
    IntegrationStatusPush,
    IntegrationSyncLog,
    PushResult,
    SyncKind,
    SyncStatus,
)
from verifyai.modules.integrations.service import (
    PROVIDER,
    TokenCache,
    _audit,
    _connection,
    call_with_token,
)
from verifyai.modules.integrations.zoho import EMPLOYEE_FORM, ZohoClient, ZohoError, can_update

RESULT_TYPE = "AI-Assisted Preliminary BGV Result"
DEFAULT_RUN_LIMIT = 50
# Stop a bulk run on these: every further call would fail the same way.
STOP_CODES = frozenset({"rate_limited", "unauthorized", "reconnect_required", "invalid_client",
                        "unavailable", "update_scope_missing"})  # fmt: skip


class BgvStatus(StrEnum):
    """Status labels sent to Zoho (derived; VerifyAI's stored outcomes are unchanged)."""

    PENDING = "PENDING"  # waiting for the candidate
    IN_PROGRESS = "IN_PROGRESS"  # documents being processed and extracted values checked
    REVIEW_REQUIRED = "REVIEW_REQUIRED"  # a BGV analyst is reviewing the AI-assisted results
    CLEAR_PRELIMINARY = "CLEAR_PRELIMINARY"  # approved: no mismatch detected
    DISCREPANCY_FOUND = "DISCREPANCY_FOUND"  # approved: an analyst confirmed a difference
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"  # approved: evidence was incomplete


class ReviewStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_REVIEW = "IN_REVIEW"
    AWAITING_CANDIDATE = "AWAITING_CANDIDATE"
    ESCALATED = "ESCALATED"
    COMPLETED = "COMPLETED"


TARGETS: tuple[m.Target, ...] = (
    m.Target("bgv_case_id", "BGV case ID", True, "The VerifyAI case ID, e.g. BGV-2026-00001."),
    m.Target("bgv_status", "BGV status", True,
             "PENDING, IN_PROGRESS, REVIEW_REQUIRED, CLEAR_PRELIMINARY, DISCREPANCY_FOUND or "
             "INSUFFICIENT_INFORMATION."),
    m.Target("review_status", "Review status", True,
             "NOT_STARTED, IN_REVIEW, AWAITING_CANDIDATE, ESCALATED or COMPLETED."),
    m.Target("completed_date", "Completed date", True,
             "The date an analyst approved the preliminary report; empty until then."),
    m.Target("result_type", "Result type", False, f'Always "{RESULT_TYPE}". Optional.'),
)  # fmt: skip
TARGET_KEYS = tuple(t.key for t in TARGETS)

_WAITING = frozenset({CaseStatus.DRAFT, CaseStatus.INVITED, CaseStatus.CONSENT_PENDING,
                      CaseStatus.INFORMATION_PENDING, CaseStatus.DOCUMENTS_PENDING})  # fmt: skip
_PROCESSING = frozenset({CaseStatus.AI_PROCESSING, CaseStatus.EXTRACTION_REVIEW})
_REVIEW = frozenset(
    {CaseStatus.PRELIMINARY_REVIEW, CaseStatus.CLARIFICATION_REQUIRED, CaseStatus.ANALYST_REVIEW}
)
_DONE = frozenset(
    {CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION, CaseStatus.PRELIMINARY_REVIEW_COMPLETED}
)
_OUTCOME_STATUS = {
    PreliminaryOutcome.NO_MISMATCH_DETECTED: BgvStatus.CLEAR_PRELIMINARY,
    PreliminaryOutcome.REVIEW_REQUIRED: BgvStatus.DISCREPANCY_FOUND,
    PreliminaryOutcome.INCOMPLETE: BgvStatus.INSUFFICIENT_INFORMATION,
}


class SyncState(StrEnum):
    READY = "READY"  # values differ from the last successful send
    UP_TO_DATE = "UP_TO_DATE"
    NOT_LINKED = "NOT_LINKED"
    CANCELLED = "CANCELLED"
    SUPERSEDED = "SUPERSEDED"
    NOT_CONNECTED = "NOT_CONNECTED"
    SCOPE_MISSING = "SCOPE_MISSING"
    MAPPING_REQUIRED = "MAPPING_REQUIRED"


STATE_MESSAGES: dict[SyncState, str] = {
    SyncState.READY: "The status in Zoho People is not up to date.",
    SyncState.UP_TO_DATE: "Zoho People already has this status.",
    SyncState.NOT_LINKED: "This candidate was not imported from Zoho People, so there is "
                          "nothing to update there.",
    SyncState.CANCELLED: "Cancelled cases are not sent to Zoho People.",
    SyncState.SUPERSEDED: "The candidate has a newer case. Only the newest case is sent to "
                          "Zoho People.",
    SyncState.NOT_CONNECTED: "Zoho People is not connected. Ask an administrator to connect it "
                             "under Integrations.",
    SyncState.SCOPE_MISSING: ZohoError("update_scope_missing").message,
    SyncState.MAPPING_REQUIRED: "An administrator must choose the Zoho fields for the BGV status "
                                "under Integrations → Zoho People.",
}  # fmt: skip
SENDABLE = frozenset({SyncState.READY, SyncState.UP_TO_DATE})


# --- mapping -----------------------------------------------------------------------------


@dataclass(frozen=True)
class StatusMappingView:
    version_no: int | None  # None = never saved (status sync is off)
    form_name: str
    fields: dict[str, str]
    date_format: str
    updated_by_name: str | None
    updated_at: datetime | None


def validate_status_mapping(fields: dict[str, str], date_format: str) -> dict[str, str]:
    unknown = set(fields) - set(TARGET_KEYS)
    if unknown:
        raise m.MappingError(f"Unknown status value: {sorted(unknown)[0]}.")
    clean: dict[str, str] = {}
    for key, value in fields.items():
        name = (value or "").strip()
        if not name:
            continue
        if not m.SOURCE_NAME.fullmatch(name):
            raise m.MappingError(
                f"The Zoho field name for {key} may contain only letters, digits, spaces, dots, "
                "dashes and underscores (up to 100 characters)."
            )
        clean[key] = name
    for t in TARGETS:
        if t.required and t.key not in clean:
            raise m.MappingError(f"{t.label} must be mapped to a Zoho field.")
    if len(set(clean.values())) != len(clean):
        raise m.MappingError("Each status value needs its own Zoho field.")
    if date_format not in m.DATE_FORMATS:
        raise m.MappingError("Choose a supported date format.")
    return clean


def _latest_mapping(db: Session, org_id: uuid.UUID) -> IntegrationStatusMapping | None:
    return db.execute(
        select(IntegrationStatusMapping)
        .where(
            IntegrationStatusMapping.organization_id == org_id,
            IntegrationStatusMapping.provider == PROVIDER.value,
        )
        .order_by(IntegrationStatusMapping.version_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def current_mapping(db: Session, org_id: uuid.UUID) -> StatusMappingView:
    row = _latest_mapping(db, org_id)
    if row is None:
        return StatusMappingView(None, EMPLOYEE_FORM, {}, m.DEFAULT_DATE_FORMAT, None, None)
    name = db.execute(select(User.full_name).where(User.id == row.created_by)).scalar_one_or_none()
    return StatusMappingView(row.version_no, row.form_name, dict(row.fields), row.date_format,
                             name, row.created_at)  # fmt: skip


def update_mapping(
    db: Session, actor: Principal, ip: str | None, *, fields: dict[str, str], date_format: str
) -> StatusMappingView:
    try:
        clean = validate_status_mapping(fields, date_format)
    except m.MappingError as exc:
        raise UnprocessableError(str(exc), extra={"reason": "invalid_mapping"}) from None
    conn = _connection(db, actor.organization_id, lock=True)  # serialise concurrent edits
    latest = _latest_mapping(db, actor.organization_id)
    if latest and dict(latest.fields) == clean and latest.date_format == date_format:
        return current_mapping(db, actor.organization_id)
    row = IntegrationStatusMapping(
        organization_id=actor.organization_id,
        provider=PROVIDER.value,
        version_no=(latest.version_no + 1) if latest else 1,
        form_name=EMPLOYEE_FORM,
        fields=clean,
        date_format=date_format,
        created_by=actor.user_id,
    )
    db.add(row)
    db.flush()
    _audit(db, actor, AuditAction.INTEGRATION_STATUS_MAPPING_UPDATED, ip,
           {"version_no": row.version_no, "mapped_values": sorted(clean),
            "date_format": date_format}, entity_id=conn.id if conn else None)  # fmt: skip
    return current_mapping(db, actor.organization_id)


# --- status values -----------------------------------------------------------------------


@dataclass(frozen=True)
class StatusValues:
    bgv_case_id: str
    bgv_status: BgvStatus
    review_status: ReviewStatus
    completed_at: datetime | None


def _escalated(db: Session, case_id: uuid.UUID) -> bool:
    run = latest_run(db, case_id)
    return run is not None and review_counts(db, run)[3] > 0


def status_values(db: Session, case: BgvCase) -> StatusValues:
    """The values VerifyAI reports for a case (not for cancelled cases)."""
    status = CaseStatus(case.status)
    completed_at: datetime | None = None
    if status in _DONE:
        approval = db.execute(
            select(ReportApproval)
            .where(ReportApproval.case_id == case.id)
            .order_by(ReportApproval.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        bgv = (
            _OUTCOME_STATUS[PreliminaryOutcome(approval.outcome)]
            if approval
            else BgvStatus.REVIEW_REQUIRED
        )
        review = ReviewStatus.COMPLETED
        completed_at = approval.created_at if approval else None
    elif status in _REVIEW:
        bgv = BgvStatus.REVIEW_REQUIRED
        if _escalated(db, case.id):
            review = ReviewStatus.ESCALATED
        elif status == CaseStatus.CLARIFICATION_REQUIRED:
            review = ReviewStatus.AWAITING_CANDIDATE
        else:
            review = ReviewStatus.IN_REVIEW
    elif status in _PROCESSING:
        bgv = BgvStatus.IN_PROGRESS
        review = (
            ReviewStatus.IN_REVIEW
            if status == CaseStatus.EXTRACTION_REVIEW
            else ReviewStatus.NOT_STARTED
        )
    else:
        bgv, review = BgvStatus.PENDING, ReviewStatus.NOT_STARTED
    return StatusValues(case.case_reference, bgv, review, completed_at)


def value_strings(v: StatusValues, date_format: str) -> dict[str, str]:
    """Every syncable value as the text sent to Zoho, keyed by target."""
    completed = (
        v.completed_at.date().strftime(m.DATE_FORMATS[date_format]) if v.completed_at else ""
    )
    return {
        "bgv_case_id": v.bgv_case_id,
        "bgv_status": v.bgv_status.value,
        "review_status": v.review_status.value,
        "completed_date": completed,
        "result_type": RESULT_TYPE,
    }


def _digest(form: str, employee_id: str, values: dict[str, str], fields: dict[str, str]) -> str:
    data = {fields[k]: values[k] for k in sorted(values)}
    raw = json.dumps({"form": form, "employee": employee_id, "data": data}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


# --- planning ----------------------------------------------------------------------------


@dataclass
class Plan:
    case: BgvCase
    link: ExternalCandidateMapping | None
    state: SyncState
    values: dict[str, str] = field(default_factory=dict)  # mapped targets only
    digest: str | None = None


@dataclass(frozen=True)
class Context:
    conn: IntegrationConnection | None
    mapping: StatusMappingView

    @property
    def config_state(self) -> SyncState | None:
        conn = self.conn
        if conn is None or conn.status != ConnectionStatus.CONNECTED.value:
            return SyncState.NOT_CONNECTED
        if not can_update(conn.scopes):
            return SyncState.SCOPE_MISSING
        if self.mapping.version_no is None:
            return SyncState.MAPPING_REQUIRED
        return None


def _context(db: Session, org_id: uuid.UUID, *, lock: bool = False) -> Context:
    return Context(_connection(db, org_id, lock=lock), current_mapping(db, org_id))


def _link(db: Session, candidate_id: uuid.UUID) -> ExternalCandidateMapping | None:
    return db.execute(
        select(ExternalCandidateMapping).where(
            ExternalCandidateMapping.candidate_id == candidate_id,
            ExternalCandidateMapping.provider == PROVIDER.value,
        )
    ).scalar_one_or_none()


def _newest_case_id(db: Session, candidate_id: uuid.UUID) -> uuid.UUID | None:
    return db.execute(
        select(BgvCase.id)
        .where(BgvCase.candidate_id == candidate_id, BgvCase.status != CaseStatus.CANCELLED.value)
        .order_by(BgvCase.created_at.desc(), BgvCase.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _last_push(db: Session, case_id: uuid.UUID) -> IntegrationStatusPush | None:
    return db.execute(
        select(IntegrationStatusPush)
        .where(IntegrationStatusPush.case_id == case_id)
        .order_by(IntegrationStatusPush.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _last_sent_digest(db: Session, case_id: uuid.UUID) -> str | None:
    return db.execute(
        select(IntegrationStatusPush.values_sha256)
        .where(
            IntegrationStatusPush.case_id == case_id,
            IntegrationStatusPush.result == PushResult.SENT.value,
        )
        .order_by(IntegrationStatusPush.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def plan_case(
    db: Session,
    ctx: Context,
    case: BgvCase,
    link: ExternalCandidateMapping | None = None,
    *,
    newest: bool | None = None,
) -> Plan:
    link = link or _link(db, case.candidate_id)
    if link is None:
        return Plan(case, None, SyncState.NOT_LINKED)
    if case.status == CaseStatus.CANCELLED.value:
        return Plan(case, link, SyncState.CANCELLED)
    if newest is None:
        newest = _newest_case_id(db, case.candidate_id) == case.id
    if not newest:
        return Plan(case, link, SyncState.SUPERSEDED)
    mp = ctx.mapping
    all_values = value_strings(status_values(db, case), mp.date_format)
    values = {k: all_values[k] for k in TARGET_KEYS if k in mp.fields}
    state = ctx.config_state
    if state is not None:
        return Plan(case, link, state, values)
    digest = _digest(mp.form_name, link.external_employee_id, values, mp.fields)
    current = _last_sent_digest(db, case.id) == digest
    return Plan(case, link, SyncState.UP_TO_DATE if current else SyncState.READY, values, digest)


# --- sending -----------------------------------------------------------------------------


def _record_id(
    settings: Settings, client: ZohoClient, cache: TokenCache, conn: IntegrationConnection,
    link: ExternalCandidateMapping,
) -> str:  # fmt: skip
    """The Zoho record ID saved at import, or looked up once by the Zoho employee ID."""
    if link.external_record_id:
        return link.external_record_id
    try:
        page = call_with_token(settings, client, cache, conn, lambda t: client.get_records(
            t, limit=1, search=("EMPLOYEEID", link.external_employee_id)))  # fmt: skip
    except ZohoError as err:
        if err.code == "zoho_error":  # Zoho answers "no records" with an error status
            raise ZohoError("record_not_found", err.zoho_code) from None
        raise
    records = [rid for rid, _ in m.flatten_records(page) if rid]
    if not records:
        raise ZohoError("record_not_found")
    link.external_record_id = records[0]  # sync bookkeeping, as in the import
    return records[0]


def _send(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    ip: str | None, ctx: Context, plan: Plan, log: IntegrationSyncLog,
) -> ZohoError | None:  # fmt: skip
    """Send one planned case. Records the attempt and audits it; returns the error, if any."""
    assert plan.link is not None and plan.digest is not None and ctx.conn is not None
    conn, mp, link = ctx.conn, ctx.mapping, plan.link
    data = {mp.fields[k]: v for k, v in plan.values.items()}
    error: ZohoError | None = None
    record_id: str | None = link.external_record_id
    try:
        record_id = _record_id(settings, client, cache, conn, link)
        rid = record_id
        call_with_token(settings, client, cache, conn, lambda t: client.update_record(
            t, form=mp.form_name, record_id=rid, values=data))  # fmt: skip
    except ZohoError as err:
        error = err
    assert mp.version_no is not None
    db.add(
        IntegrationStatusPush(
            organization_id=actor.organization_id,
            case_id=plan.case.id,
            candidate_id=plan.case.candidate_id,
            provider=PROVIDER.value,
            external_employee_id=link.external_employee_id,
            external_record_id=record_id,
            mapping_version=mp.version_no,
            values=plan.values,
            values_sha256=plan.digest,
            result=(PushResult.FAILED if error else PushResult.SENT).value,
            error_code=error.code if error else None,
            zoho_code=error.zoho_code if error else None,
            sync_log_id=log.id,
            triggered_by=actor.user_id,
        )
    )
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.INTEGRATION_STATUS_PUSHED,
            outcome=AuditOutcome.FAILURE if error else AuditOutcome.SUCCESS,
            actor_type=ActorType.USER,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="bgv_case",
            entity_id=str(plan.case.id),
            case_id=plan.case.id,
            ip_address=ip,
            details={
                "provider": PROVIDER.value,
                "bgv_status": plan.values.get("bgv_status"),
                "review_status": plan.values.get("review_status"),
                "sent_values": sorted(plan.values),
                "mapping_version": mp.version_no,
                "error": error.code if error else None,
                "zoho_code": error.zoho_code if error else None,
            },
        ),
    )
    if error is None:
        conn.last_sync_at = datetime.now(UTC)
    db.flush()
    return error


def _finish(log: IntegrationSyncLog, summary: dict[str, int]) -> None:
    failed, sent = summary.get("failed", 0), summary.get("sent", 0)
    log.status = (
        SyncStatus.FAILED.value if failed and not sent
        else SyncStatus.PARTIAL.value if failed
        else SyncStatus.SUCCEEDED.value
    )  # fmt: skip
    log.finished_at, log.summary = datetime.now(UTC), summary


# --- case view and single-case sync ------------------------------------------------------


@dataclass(frozen=True)
class ValueRow:
    key: str
    label: str
    zoho_field: str | None
    value: str


@dataclass(frozen=True)
class PushView:
    result: str
    at: datetime
    by_name: str | None
    values: dict[str, str]
    error: str | None


@dataclass(frozen=True)
class CaseSyncView:
    case_id: uuid.UUID
    case_reference: str
    external_employee_id: str | None
    state: str
    message: str
    can_sync: bool
    mapping_version: int | None
    values: list[ValueRow]
    last_push: PushView | None


def _case(db: Session, case_id: uuid.UUID) -> BgvCase:
    case = db.get(BgvCase, case_id)  # other organisations' cases are invisible (RLS) -> 404
    if case is None:
        raise NotFoundError("Case not found")
    return case


def _case_view(db: Session, ctx: Context, plan: Plan) -> CaseSyncView:
    mp = ctx.mapping
    if plan.state in (SyncState.NOT_LINKED, SyncState.CANCELLED, SyncState.SUPERSEDED):
        rows: list[ValueRow] = []
    else:
        shown = [t for t in TARGETS if t.key in mp.fields] if mp.fields else list(TARGETS[:4])
        all_values = value_strings(status_values(db, plan.case), mp.date_format)
        rows = [ValueRow(t.key, t.label, mp.fields.get(t.key), all_values[t.key]) for t in shown]
    last = _last_push(db, plan.case.id)
    last_view = None
    if last is not None:
        name = (
            db.execute(
                select(User.full_name).where(User.id == last.triggered_by)
            ).scalar_one_or_none()
            if last.triggered_by
            else None
        )
        error = ZohoError(last.error_code).message if last.error_code else None
        last_view = PushView(last.result, last.created_at, name, dict(last.values), error)
    return CaseSyncView(
        case_id=plan.case.id,
        case_reference=plan.case.case_reference,
        external_employee_id=plan.link.external_employee_id if plan.link else None,
        state=plan.state.value,
        message=STATE_MESSAGES[plan.state],
        can_sync=plan.state in SENDABLE,
        mapping_version=mp.version_no,
        values=rows,
        last_push=last_view,
    )


def case_sync(db: Session, actor: Principal, case_id: uuid.UUID) -> CaseSyncView:
    case = _case(db, case_id)
    ctx = _context(db, actor.organization_id)
    return _case_view(db, ctx, plan_case(db, ctx, case))


def _refuse(plan: Plan) -> NoReturn:
    raise InvalidStateError(STATE_MESSAGES[plan.state], extra={"reason": plan.state.value.lower()})


def sync_case(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    limiter: SlidingWindowLimiter, ip: str | None, case_id: uuid.UUID, *, force: bool = False,
) -> CaseSyncView:  # fmt: skip
    """Send one case's status to Zoho. Unchanged values are not re-sent unless ``force``."""
    if not limiter.hit(str(actor.user_id)):
        raise TooManyRequestsError(TOO_MANY)
    case = _case(db, case_id)
    ctx = _context(db, actor.organization_id, lock=True)  # one sync per organisation at a time
    plan = plan_case(db, ctx, case)
    if plan.state not in SENDABLE:
        _refuse(plan)
    if plan.state == SyncState.UP_TO_DATE and not force:
        return _case_view(db, ctx, plan)
    log = _start_log(db, actor, SyncKind.STATUS_PUSH)
    error = _send(db, actor, settings, client, cache, ip, ctx, plan, log)
    _finish(log, {"cases": 1, "sent": 0 if error else 1, "failed": 1 if error else 0})
    if error is not None:
        db.commit()  # keep the failed attempt, its sync log and audit record
        raise UnprocessableError(error.message, extra={"reason": error.code})
    db.flush()
    return _case_view(db, ctx, plan_case(db, ctx, case, plan.link, newest=True))


# --- bulk sync of changed cases ----------------------------------------------------------


@dataclass(frozen=True)
class RunItem:
    case_id: uuid.UUID
    case_reference: str
    result: str  # SENT | FAILED
    bgv_status: str | None
    review_status: str | None
    error: str | None


@dataclass(frozen=True)
class RunView:
    summary: dict[str, int]
    items: list[RunItem]
    stopped_early: bool
    message: str


def _linked_cases(db: Session, org_id: uuid.UUID) -> list[tuple[BgvCase, ExternalCandidateMapping]]:
    """Each Zoho-linked candidate's newest case that is not cancelled, oldest first."""
    rows = db.execute(
        select(BgvCase, ExternalCandidateMapping)
        .join(
            ExternalCandidateMapping, ExternalCandidateMapping.candidate_id == BgvCase.candidate_id
        )
        .where(
            BgvCase.organization_id == org_id,
            ExternalCandidateMapping.provider == PROVIDER.value,
            BgvCase.status != CaseStatus.CANCELLED.value,
        )
        .order_by(BgvCase.created_at.desc(), BgvCase.id.desc())
    ).all()
    newest: dict[uuid.UUID, tuple[BgvCase, ExternalCandidateMapping]] = {}
    for case, link in rows:
        newest.setdefault(case.candidate_id, (case, link))
    return sorted(newest.values(), key=lambda r: (r[0].created_at, r[0].id))


def sync_changed(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    ip: str | None, *, limit: int = DEFAULT_RUN_LIMIT,
) -> RunView:  # fmt: skip
    """Send every Zoho-linked case whose status changed since it was last sent (up to
    ``limit`` sends). Stops early when Zoho refuses in a way every further call would share."""
    ctx = _context(db, actor.organization_id, lock=True)
    if (state := ctx.config_state) is not None:
        raise InvalidStateError(STATE_MESSAGES[state], extra={"reason": state.value.lower()})
    log = _start_log(db, actor, SyncKind.STATUS_PUSH)
    counts: Counter[str] = Counter()
    items: list[RunItem] = []
    stopped = False
    for case, link in _linked_cases(db, actor.organization_id):
        counts["checked"] += 1
        plan = plan_case(db, ctx, case, link, newest=True)
        if plan.state == SyncState.UP_TO_DATE:
            counts["unchanged"] += 1
            continue
        if stopped or counts["sent"] + counts["failed"] >= limit:
            counts["remaining"] += 1
            continue
        error = _send(db, actor, settings, client, cache, ip, ctx, plan, log)
        counts["failed" if error else "sent"] += 1
        items.append(RunItem(case.id, case.case_reference,
                             (PushResult.FAILED if error else PushResult.SENT).value,
                             plan.values.get("bgv_status"), plan.values.get("review_status"),
                             error.message if error else None))  # fmt: skip
        if error is not None and error.code in STOP_CODES:
            stopped = True
    summary = {k: counts.get(k, 0) for k in ("checked", "sent", "unchanged", "failed", "remaining")}
    _finish(log, summary)
    _audit(db, actor, AuditAction.INTEGRATION_STATUS_SYNC_RUN, ip,
           {**summary, "mapping_version": ctx.mapping.version_no, "stopped_early": stopped},
           AuditOutcome.FAILURE if summary["failed"] and not summary["sent"]
           else AuditOutcome.SUCCESS, ctx.conn.id if ctx.conn else None)  # fmt: skip
    db.flush()
    if stopped:
        message = "Zoho People stopped accepting updates, so the run stopped early. " + (
            items[-1].error or ""
        )
    elif summary["sent"] == 0 and summary["failed"] == 0:
        message = "Every linked case is already up to date in Zoho People."
    else:
        message = f"Sent {summary['sent']} case status(es) to Zoho People."
        if summary["remaining"]:
            message += f" {summary['remaining']} more changed case(s) remain; run the sync again."
    return RunView(summary, items, stopped, message.strip())
