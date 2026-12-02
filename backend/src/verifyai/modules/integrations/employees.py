"""Zoho People employee import, Milestone 2: field mapping and import preview.

* The field mapping is versioned (each change is a new row) and audited.
* Field discovery returns Zoho field *names* from a small sample - never values.
* The preview reads one page of employees from Zoho (live, nothing is stored), maps it with the
  current mapping, flags rows that cannot be imported and hints at candidates that probably
  already exist (same email). Only counts go to the sync history and audit log.
* Milestone 3: importing selected employees creates, links or updates candidates. The link
  table ``external_candidate_mappings`` (unique per Zoho employee ID and per candidate) is
  the duplicate guard; linking an existing candidate by email needs HR's confirmation.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import NoReturn, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from verifyai.core.config import Settings
from verifyai.core.errors import InvalidStateError, TooManyRequestsError, UnprocessableError
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidates.schemas import joining_date_ok, normalise_phone
from verifyai.modules.candidates.service import CANDIDATE_PREFIX
from verifyai.modules.cases.codes import next_code
from verifyai.modules.cases.models import Candidate
from verifyai.modules.identity.models import User
from verifyai.modules.identity.service import Principal
from verifyai.modules.integrations import mapping as m
from verifyai.modules.integrations.models import (
    ConnectionStatus,
    ExternalCandidateMapping,
    ImportResult,
    IntegrationConnection,
    IntegrationFieldMapping,
    IntegrationSyncLog,
    LinkMethod,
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
from verifyai.modules.integrations.zoho import EMPLOYEE_FORM, MAX_PAGE, ZohoClient, ZohoError

DISCOVERY_SAMPLE = 25
TOO_MANY = "Too many Zoho requests. Wait a few minutes and try again."
NOT_FOUND = "Not found on this Zoho page any more. Refresh the preview and try again."
NOT_CONNECTED_FOR_HR = (
    "Zoho People is not connected. Ask an administrator to connect it under Integrations."
)


class Actor(Protocol):
    """Who imports: a signed-in staff member, or the system (a Zoho webhook, no user)."""

    @property
    def organization_id(self) -> uuid.UUID: ...

    @property
    def user_id(self) -> uuid.UUID | None: ...


@dataclass(frozen=True)
class SystemActor:
    organization_id: uuid.UUID
    user_id: None = None


# --- mapping -----------------------------------------------------------------------------


@dataclass(frozen=True)
class MappingView:
    version_no: int | None  # None = defaults, never saved
    form_name: str
    fields: dict[str, str]
    date_format: str
    updated_by_name: str | None
    updated_at: datetime | None


def _latest(db: Session, org_id: uuid.UUID) -> IntegrationFieldMapping | None:
    return db.execute(
        select(IntegrationFieldMapping)
        .where(
            IntegrationFieldMapping.organization_id == org_id,
            IntegrationFieldMapping.provider == PROVIDER.value,
        )
        .order_by(IntegrationFieldMapping.version_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def current_mapping(db: Session, org_id: uuid.UUID) -> MappingView:
    row = _latest(db, org_id)
    if row is None:
        return MappingView(None, EMPLOYEE_FORM, dict(m.DEFAULT_FIELDS), m.DEFAULT_DATE_FORMAT,
                           None, None)  # fmt: skip
    name = db.execute(select(User.full_name).where(User.id == row.created_by)).scalar_one_or_none()
    return MappingView(row.version_no, row.form_name, dict(row.fields), row.date_format, name,
                       row.created_at)  # fmt: skip


def update_mapping(
    db: Session, actor: Principal, ip: str | None, *, fields: dict[str, str], date_format: str
) -> MappingView:
    try:
        clean = m.validate_mapping(fields, date_format)
    except m.MappingError as exc:
        raise UnprocessableError(str(exc), extra={"reason": "invalid_mapping"}) from None
    # Serialise concurrent edits per organisation on the connection row.
    conn = _connection(db, actor.organization_id, lock=True)
    latest = _latest(db, actor.organization_id)
    if latest and dict(latest.fields) == clean and latest.date_format == date_format:
        return current_mapping(db, actor.organization_id)
    row = IntegrationFieldMapping(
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
    _audit(db, actor, AuditAction.INTEGRATION_MAPPING_UPDATED, ip,
           {"version_no": row.version_no, "mapped_fields": sorted(clean),
            "date_format": date_format}, entity_id=conn.id if conn else None)  # fmt: skip
    return current_mapping(db, actor.organization_id)


# --- shared ------------------------------------------------------------------------------


def _connected(db: Session, actor: Principal, message: str | None = None) -> IntegrationConnection:
    conn = _connection(db, actor.organization_id, lock=True)
    if conn is None or conn.status == ConnectionStatus.DISCONNECTED.value:
        raise InvalidStateError(
            message or ZohoError("not_connected").message, extra={"reason": "not_connected"}
        )
    if conn.status == ConnectionStatus.ERROR.value:
        raise InvalidStateError(
            message or ZohoError("reconnect_required").message,
            extra={"reason": "reconnect_required"},
        )
    return conn


def _failed(
    db: Session, actor: Principal, conn: IntegrationConnection, log: IntegrationSyncLog | None,
    ip: str | None, action: AuditAction, err: ZohoError,
) -> NoReturn:  # fmt: skip
    """Keep the sync log and audit record of a failed Zoho call, then fail the request."""
    if log is not None:
        log.status, log.finished_at, log.error_code = (
            SyncStatus.FAILED.value,
            datetime.now(UTC),
            err.code,
        )
    _audit(db, actor, action, ip, {"error": err.code, "zoho_code": err.zoho_code},
           AuditOutcome.FAILURE, conn.id)  # fmt: skip
    db.commit()
    raise UnprocessableError(err.message, extra={"reason": err.code})


def discover_fields(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    ip: str | None,
) -> list[str]:  # fmt: skip
    conn = _connected(db, actor)
    try:
        page = call_with_token(
            settings, client, cache, conn, lambda t: client.get_records(t, limit=DISCOVERY_SAMPLE)
        )
    except ZohoError as err:
        _failed(db, actor, conn, None, ip, AuditAction.INTEGRATION_FIELDS_LISTED, err)
    names = m.field_names(m.flatten_records(page))
    _audit(db, actor, AuditAction.INTEGRATION_FIELDS_LISTED, ip,
           {"field_count": len(names)}, entity_id=conn.id)  # fmt: skip
    return names


# --- reading and planning (shared by preview and import) ---------------------------------


class Action(StrEnum):
    """What an import would do with an employee (shown in the preview)."""

    CREATE = "CREATE"  # no candidate yet -> a new candidate
    UPDATE = "UPDATE"  # already linked by Zoho employee ID -> allowed fields are updated
    LINK = "LINK"  # a candidate has the same email -> link it (HR confirms first)
    BLOCKED = "BLOCKED"  # cannot be imported (see issues)


@dataclass(frozen=True)
class ExistingCandidate:
    id: uuid.UUID
    candidate_code: str
    match: str  # "ZOHO_ID" (linked earlier) or "EMAIL" (same email, not linked)


@dataclass
class Planned:
    employee: m.MappedEmployee
    action: Action
    candidate: Candidate | None = None
    link: ExternalCandidateMapping | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def existing(self) -> ExistingCandidate | None:
        if self.candidate is None:
            return None
        match = "ZOHO_ID" if self.link is not None else "EMAIL"
        return ExistingCandidate(self.candidate.id, self.candidate.candidate_code, match)


@dataclass
class _Page:
    planned: list[Planned]
    raw_count: int
    present_fields: set[str]
    note: str | None


def _read(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    conn: IntegrationConnection, mp: MappingView, log: IntegrationSyncLog, ip: str | None,
    action: AuditAction, *, start: int, limit: int, search: tuple[str, str] | None,
) -> _Page:  # fmt: skip
    """Read one Zoho page with the current mapping and plan what an import would do."""
    note = None
    try:
        page = call_with_token(
            settings,
            client,
            cache,
            conn,
            lambda t: client.get_records(
                t, form=mp.form_name, start=start, limit=limit, search=search
            ),
        )
    except ZohoError as err:
        if search is None or err.code != "zoho_error":
            _failed(db, actor, conn, log, ip, action, err)
        # Zoho answers a search without matches with an error status.
        page = []
        note = f"Zoho People found no matching employee (Zoho code {err.zoho_code})."
    records = m.flatten_records(page)
    mapped = [m.map_record(rid, row, mp.fields, mp.date_format) for rid, row in records]
    return _Page(_plan(db, mapped), len(page), {k for _, row in records for k in row}, note)


def _plan(db: Session, mapped: list[m.MappedEmployee]) -> list[Planned]:
    # The same person must not be imported twice from one page.
    emails = Counter(e.email for e in mapped if e.email)
    ids = Counter(e.external_employee_id for e in mapped if e.external_employee_id)
    for e in mapped:
        if e.email and emails[e.email] > 1:
            e.issues.append("Another employee on this page has the same email.")
        if e.external_employee_id and ids[e.external_employee_id] > 1:
            e.issues.append("Another employee on this page has the same Zoho employee ID.")

    links: dict[str, ExternalCandidateMapping] = {}
    if ids:
        links = {
            x.external_employee_id: x
            for x in db.execute(
                select(ExternalCandidateMapping).where(
                    ExternalCandidateMapping.provider == PROVIDER.value,
                    ExternalCandidateMapping.external_employee_id.in_(list(ids)),
                )
            ).scalars()
        }
    by_email: dict[str, Candidate] = {}
    if emails:
        by_email = {
            c.email: c
            for c in db.execute(
                select(Candidate).where(func.lower(Candidate.email).in_(list(emails)))
            ).scalars()
        }
    candidates = {c.id: c for c in by_email.values()}
    linked_ids = [x.candidate_id for x in links.values() if x.candidate_id not in candidates]
    if linked_ids:
        for c in db.execute(select(Candidate).where(Candidate.id.in_(linked_ids))).scalars():
            candidates[c.id] = c
    # Candidates found by email that are already linked to some Zoho employee.
    already_linked: set[uuid.UUID] = set()
    if by_email:
        already_linked = set(
            db.execute(
                select(ExternalCandidateMapping.candidate_id).where(
                    ExternalCandidateMapping.provider == PROVIDER.value,
                    ExternalCandidateMapping.candidate_id.in_([c.id for c in by_email.values()]),
                )
            ).scalars()
        )

    out: list[Planned] = []
    for e in mapped:
        link = links.get(e.external_employee_id or "")
        if link is not None:
            cand = candidates[link.candidate_id]
            p = Planned(e, Action.UPDATE if e.ready else Action.BLOCKED, cand, link)
            if e.email and e.email != cand.email:
                p.warnings.append(
                    "The email in Zoho differs from the candidate's email in VerifyAI. "
                    "The email is not changed."
                )
            out.append(p)
            continue
        same_email = by_email.get(e.email or "")
        if same_email is not None:
            if same_email.id in already_linked:
                e.issues.append(
                    f"{same_email.candidate_code} has the same email but is already linked to "
                    "another Zoho employee."
                )
            out.append(Planned(e, Action.LINK if e.ready else Action.BLOCKED, same_email))
            continue
        out.append(Planned(e, Action.CREATE if e.ready else Action.BLOCKED))
    return out


def _start_log(db: Session, actor: Principal, kind: SyncKind) -> IntegrationSyncLog:
    log = IntegrationSyncLog(
        organization_id=actor.organization_id,
        provider=PROVIDER.value,
        kind=kind.value,
        status=SyncStatus.RUNNING.value,
        triggered_by=actor.user_id,
        summary={},
    )
    db.add(log)
    db.flush()
    return log


# --- preview -----------------------------------------------------------------------------


@dataclass
class PreviewRow:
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
    action: str
    issues: list[str]
    warnings: list[str]
    existing_candidate: ExistingCandidate | None = None


@dataclass
class PreviewView:
    items: list[PreviewRow]
    start: int
    limit: int
    next_start: int | None
    mapping_version: int | None
    missing_source_fields: list[str]
    summary: dict[str, int] = field(default_factory=dict)
    note: str | None = None


def preview(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    limiter: SlidingWindowLimiter, ip: str | None, *, start: int, limit: int,
    search: tuple[str, str] | None,
) -> PreviewView:  # fmt: skip
    if not limiter.hit(str(actor.user_id)):
        raise TooManyRequestsError(TOO_MANY)
    conn = _connected(db, actor, NOT_CONNECTED_FOR_HR)
    mp = current_mapping(db, actor.organization_id)
    limit = max(1, min(limit, MAX_PAGE))
    log = _start_log(db, actor, SyncKind.EMPLOYEE_PREVIEW)
    page = _read(db, actor, settings, client, cache, conn, mp, log, ip,
                 AuditAction.INTEGRATION_EMPLOYEES_PREVIEWED,
                 start=start, limit=limit, search=search)  # fmt: skip
    rows = [
        PreviewRow(
            zoho_record_id=p.employee.zoho_record_id,
            external_employee_id=p.employee.external_employee_id,
            full_name=p.employee.full_name,
            email=p.employee.email,
            phone=p.employee.phone,
            department=p.employee.department,
            designation=p.employee.designation,
            joining_date=p.employee.joining_date,
            location=p.employee.location,
            employment_status=p.employee.employment_status,
            ready=p.action is not Action.BLOCKED,
            action=p.action.value,
            issues=p.employee.issues,
            warnings=p.warnings,
            existing_candidate=p.existing,
        )
        for p in page.planned
    ]
    present = page.present_fields
    missing = sorted(t for t, src in mp.fields.items() if page.planned and src not in present)
    summary = {
        "fetched": len(rows),
        "ready": sum(r.ready for r in rows),
        "with_issues": sum(not r.ready for r in rows),
        "already_in_verifyai": sum(r.existing_candidate is not None for r in rows),
        "already_linked": sum(p.link is not None for p in page.planned),
    }
    log.status, log.finished_at, log.summary = (
        SyncStatus.SUCCEEDED.value,
        datetime.now(UTC),
        summary,
    )
    _audit(db, actor, AuditAction.INTEGRATION_EMPLOYEES_PREVIEWED, ip,
           {**summary, "start": start, "limit": limit,
            "search_column": search[0] if search else None,  # never the searched value
            "mapping_version": mp.version_no}, entity_id=conn.id)  # fmt: skip
    db.flush()
    return PreviewView(
        items=rows,
        start=start,
        limit=limit,
        next_start=start + limit if search is None and page.raw_count >= limit else None,
        mapping_version=mp.version_no,
        missing_source_fields=missing,
        summary=summary,
        note=page.note,
    )


# --- import ------------------------------------------------------------------------------


class ItemResult(StrEnum):
    CREATED = "CREATED"
    LINKED = "LINKED"
    UPDATED = "UPDATED"
    UNCHANGED = "UNCHANGED"
    SKIPPED = "SKIPPED"
    NOT_FOUND = "NOT_FOUND"


@dataclass
class ImportItem:
    external_employee_id: str
    full_name: str | None
    result: str
    candidate: ExistingCandidate | None = None
    changed_fields: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


@dataclass
class ImportView:
    items: list[ImportItem]
    summary: dict[str, int]
    mapping_version: int | None


# Candidate fields an import may fill or update. An import never changes the email (it is the
# candidate's portal sign-in address) or the candidate code, and never blanks a field.
ALLOWED_FIELDS = ("full_name", "phone", "position", "department", "location",
                  "expected_joining_date")  # fmt: skip


def candidate_values(e: m.MappedEmployee) -> tuple[dict[str, object], list[str]]:
    """VerifyAI candidate values from a mapped employee (empty Zoho values are left out)."""
    warnings: list[str] = []
    phone: str | None = None
    if e.phone:
        try:
            phone = normalise_phone(e.phone)
        except ValueError:
            warnings.append("The phone number in Zoho is not in a usable format; not imported.")
    joining = e.joining_date
    if joining is not None and not joining_date_ok(joining):
        warnings.append("The joining date in Zoho is outside 2000-2100; not imported.")
        joining = None
    values: dict[str, object] = {
        "full_name": e.full_name,
        "phone": phone,
        "position": e.designation,
        "department": e.department,
        "location": e.location,
        "expected_joining_date": joining,
    }
    return {k: v for k, v in values.items() if v is not None}, warnings


def _apply(cand: Candidate, values: dict[str, object]) -> list[str]:
    changed = [k for k in ALLOWED_FIELDS if k in values and getattr(cand, k) != values[k]]
    for k in changed:
        setattr(cand, k, values[k])
    return changed


def _candidate_audit(
    db: Session, actor: Actor, ip: str | None, action: AuditAction, cand: Candidate,
    details: dict[str, object],
) -> None:  # fmt: skip
    audit.record(
        db,
        AuditEvent(
            action=action,
            outcome=AuditOutcome.SUCCESS,
            actor_type=ActorType.USER if actor.user_id else ActorType.SYSTEM,
            organization_id=actor.organization_id,
            actor_id=actor.user_id,
            entity_type="candidate",
            entity_id=str(cand.id),
            ip_address=ip,
            # Codes and field names only - never the personal data itself.
            details={"candidate_code": cand.candidate_code, "source": PROVIDER.value, **details},
        ),
    )


def import_employees(
    db: Session, actor: Principal, settings: Settings, client: ZohoClient, cache: TokenCache,
    limiter: SlidingWindowLimiter, ip: str | None, *, start: int, limit: int,
    search: tuple[str, str] | None, employee_ids: list[str], confirm_email_links: bool,
) -> ImportView:  # fmt: skip
    """Import the selected employees of one Zoho page.

    The page is re-read from Zoho here; the browser's copy of the data is never trusted.
    Per employee: linked by Zoho employee ID -> update the allowed fields; otherwise a
    candidate with the same email -> link it (only when HR confirmed); otherwise create a
    candidate. The connection row stays locked for the whole import, so imports in one
    organisation run one at a time; the unique links are the final duplicate guard.
    """
    if not limiter.hit(str(actor.user_id)):
        raise TooManyRequestsError(TOO_MANY)
    conn = _connected(db, actor, NOT_CONNECTED_FOR_HR)
    mp = current_mapping(db, actor.organization_id)
    limit = max(1, min(limit, MAX_PAGE))
    log = _start_log(db, actor, SyncKind.EMPLOYEE_IMPORT)
    page = _read(db, actor, settings, client, cache, conn, mp, log, ip,
                 AuditAction.INTEGRATION_EMPLOYEES_IMPORTED,
                 start=start, limit=limit, search=search)  # fmt: skip

    wanted = list(dict.fromkeys(i.strip() for i in employee_ids if i.strip()))
    first: dict[str, Planned] = {}
    for p in page.planned:
        first.setdefault(p.employee.external_employee_id or "", p)

    now = datetime.now(UTC)
    items: list[ImportItem] = []
    for ext_id in wanted:
        planned = first.get(ext_id)
        if planned is None:
            items.append(ImportItem(ext_id, None, ItemResult.NOT_FOUND.value, messages=[NOT_FOUND]))
            continue
        items.append(_import_item(db, actor, ip, mp, planned, now, confirm_email_links))

    counts = Counter(i.result for i in items)
    summary = {
        "selected": len(wanted),
        **{r.value.lower(): counts.get(r.value, 0) for r in ItemResult},
    }
    problems = counts.get(ItemResult.SKIPPED.value, 0) + counts.get(ItemResult.NOT_FOUND.value, 0)
    log.status = SyncStatus.PARTIAL.value if problems else SyncStatus.SUCCEEDED.value
    log.finished_at, log.summary = datetime.now(UTC), summary
    conn.last_sync_at = log.finished_at
    _audit(db, actor, AuditAction.INTEGRATION_EMPLOYEES_IMPORTED, ip,
           {**summary, "mapping_version": mp.version_no,
            "search_column": search[0] if search else None},
           entity_id=conn.id)  # fmt: skip
    db.flush()
    return ImportView(items, summary, mp.version_no)


def _import_item(
    db: Session, actor: Actor, ip: str | None, mp: MappingView, p: Planned, now: datetime,
    confirm_email_links: bool,
) -> ImportItem:  # fmt: skip
    e = p.employee
    item = ImportItem(e.external_employee_id or "", e.full_name, ItemResult.SKIPPED.value,
                      p.existing)  # fmt: skip
    if p.action is Action.BLOCKED:
        item.messages = [i for i in e.issues if m.blocking(i)]
        return item
    if p.action is Action.LINK and not confirm_email_links:
        code = p.candidate.candidate_code if p.candidate else ""
        item.messages = [f"{code} has the same email. Confirm linking to import this employee."]
        return item
    values, warnings = candidate_values(e)
    item.messages = [i for i in e.issues if not m.blocking(i)] + p.warnings + warnings
    try:
        with db.begin_nested():
            cand, link, result, changed = _write(db, actor, mp, p, values, now)
    except IntegrityError:
        item.messages.append("This employee changed in VerifyAI at the same time. Try again.")
        return item
    item.result, item.changed_fields = result.value, changed
    item.candidate = ExistingCandidate(cand.id, cand.candidate_code, "ZOHO_ID")
    link_id = str(link.id)
    if result is ItemResult.CREATED:
        _candidate_audit(db, actor, ip, AuditAction.CANDIDATE_CREATED, cand,
                         {"fields": sorted(values), "link_id": link_id})  # fmt: skip
        return item
    if result is ItemResult.LINKED:
        _candidate_audit(db, actor, ip, AuditAction.INTEGRATION_CANDIDATE_LINKED, cand,
                         {"link_method": LinkMethod.LINKED_BY_EMAIL.value,
                          "link_id": link_id})  # fmt: skip
    if changed:
        _candidate_audit(db, actor, ip, AuditAction.CANDIDATE_UPDATED_FROM_INTEGRATION, cand,
                         {"fields": changed, "link_id": link_id})  # fmt: skip
    return item


def _write(
    db: Session, actor: Actor, mp: MappingView, p: Planned, values: dict[str, object],
    now: datetime,
) -> tuple[Candidate, ExternalCandidateMapping, ItemResult, list[str]]:  # fmt: skip
    e = p.employee
    if p.action is Action.CREATE:
        cand = Candidate(
            organization_id=actor.organization_id,
            candidate_code=next_code(db, actor.organization_id, Candidate.candidate_code,
                                     Candidate.organization_id, CANDIDATE_PREFIX),
            email=e.email,
            created_by=actor.user_id,
        )  # fmt: skip
        _apply(cand, values)
        db.add(cand)
        db.flush()
        link = _new_link(actor, cand, e, LinkMethod.CREATED, ImportResult.CREATED, mp, now)
        db.add(link)
        db.flush()
        return cand, link, ItemResult.CREATED, sorted(values)

    if p.candidate is None:  # pragma: no cover - LINK/UPDATE always carry the candidate
        raise InvalidStateError("Candidate missing")
    cand = p.candidate
    changed = _apply(cand, values)
    if p.action is Action.LINK:
        link = _new_link(actor, cand, e, LinkMethod.LINKED_BY_EMAIL, ImportResult.LINKED, mp, now)
        db.add(link)
        db.flush()
        return cand, link, ItemResult.LINKED, changed

    if p.link is None:  # pragma: no cover
        raise InvalidStateError("Link missing")
    link = p.link
    result = ImportResult.UPDATED if changed else ImportResult.UNCHANGED
    link.last_result, link.last_synced_at, link.last_synced_by = result.value, now, actor.user_id
    link.mapping_version, link.external_record_id = mp.version_no, e.zoho_record_id
    db.flush()
    return cand, link, ItemResult(result.value), changed


def _new_link(
    actor: Actor, cand: Candidate, e: m.MappedEmployee, method: LinkMethod,
    result: ImportResult, mp: MappingView, now: datetime,
) -> ExternalCandidateMapping:  # fmt: skip
    return ExternalCandidateMapping(
        organization_id=actor.organization_id,
        candidate_id=cand.id,
        provider=PROVIDER.value,
        external_employee_id=e.external_employee_id,
        external_record_id=e.zoho_record_id,
        link_method=method.value,
        last_result=result.value,
        last_synced_at=now,
        last_synced_by=actor.user_id,
        mapping_version=mp.version_no,
        created_by=actor.user_id,
    )
