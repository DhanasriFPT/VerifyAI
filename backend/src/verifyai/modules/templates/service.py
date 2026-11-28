"""Internal reference templates: analyse a sample, create versions, retire, list and load the
active versions for screening.

Template samples are the organisation's own material (see ``TemplateSource``). Nothing is
fetched from government websites or systems, and nothing is sent to any outside service.
"""

from __future__ import annotations

import base64
import hashlib
import io
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.errors import InvalidStateError, NotFoundError, UnprocessableError
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.documents.validation import UploadRejectedError, validate_upload
from verifyai.modules.identity.service import Principal
from verifyai.modules.screening import codes as qr
from verifyai.modules.screening import pages
from verifyai.modules.screening.domain import TemplateRef
from verifyai.modules.templates.models import ReferenceTemplate, TemplateSource, TemplateStatus

MAX_WIDTH = 1000
SAMPLE_MAX_PAGES = 5


@dataclass(frozen=True)
class SampleAnalysis:
    image: bytes  # PNG of page 1
    width: int
    height: int
    has_text_layer: bool
    suggested_labels: list[str]
    fonts: list[str]
    codes: list[dict[str, Any]]


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _validated(filename: str | None, declared: str | None, data: bytes, max_bytes: int) -> str:
    try:
        return validate_upload(
            filename, declared, data, max_bytes, max_pages=SAMPLE_MAX_PAGES
        ).content_type
    except UploadRejectedError as exc:
        raise UnprocessableError(exc.message, extra={"reason": exc.code}) from exc


def analyze_sample(data: bytes, content_type: str) -> SampleAnalysis:
    """Page image, printed labels, fonts and readable codes of a template sample."""
    imgs = pages.render_pages(data, content_type, max_pages=1, scale=1.5)
    if not imgs:
        raise UnprocessableError("The sample could not be read.")
    page = imgs[0]
    if page.width > MAX_WIDTH:
        page = page.resize(
            (MAX_WIDTH, round(page.height * MAX_WIDTH / page.width)), Image.Resampling.LANCZOS
        )
    text = pages.text_layer(data, content_type, max_pages=1)
    found = qr.decode([page]) if qr.decoder_version() else []
    return SampleAnalysis(
        image=_png(page),
        width=page.width,
        height=page.height,
        has_text_layer=bool(text.strip()),
        suggested_labels=pages.suggested_labels(text),
        fonts=pages.pdf_fonts(data, content_type),
        codes=[{"format": c.format, "box": c.box} for c in found],
    )


def analyze_upload(
    filename: str | None, declared: str | None, data: bytes, max_bytes: int
) -> dict[str, Any]:
    ct = _validated(filename, declared, data, max_bytes)
    a = analyze_sample(data, ct)
    return {
        "image_data_url": "data:image/png;base64," + base64.b64encode(a.image).decode("ascii"),
        "width": a.width,
        "height": a.height,
        "has_text_layer": a.has_text_layer,
        "suggested_labels": a.suggested_labels,
        "fonts": a.fonts,
        "suggested_regions": [{"label": "QR code", "kind": "QR_CODE", **c["box"]} for c in a.codes],
    }


def _event(
    actor: Principal, action: AuditAction, t: ReferenceTemplate, ip: str | None, **details: Any
) -> AuditEvent:
    return AuditEvent(
        action=action,
        outcome=AuditOutcome.SUCCESS,
        actor_type=ActorType.USER,
        actor_id=actor.user_id,
        organization_id=actor.organization_id,
        entity_type="reference_template",
        entity_id=str(t.id),
        ip_address=ip,
        details={
            "name": t.name,
            "version_no": t.version_no,
            "document_type": t.document_type,
            **details,
        },
    )


def create(
    db: Session,
    storage: Any,
    actor: Principal,
    meta: dict[str, Any],
    filename: str | None,
    declared: str | None,
    data: bytes,
    max_bytes: int,
    ip: str | None,
) -> ReferenceTemplate:
    """A new template, or a new version of ``meta['template_key']`` (which retires the
    previous active version)."""
    ct = _validated(filename, declared, data, max_bytes)
    analysis = analyze_sample(data, ct)
    key: uuid.UUID = meta.get("template_key") or uuid.uuid4()
    previous = list(
        db.execute(
            select(ReferenceTemplate)
            .where(ReferenceTemplate.template_key == key)
            .order_by(ReferenceTemplate.version_no.desc())
        ).scalars()
    )
    if meta.get("template_key") and not previous:
        raise NotFoundError("Template not found")
    if previous and previous[0].document_type != meta["document_type"]:
        raise UnprocessableError("A new version must keep the template's document type.")
    now = datetime.now(UTC)
    for p in previous:
        if p.status == TemplateStatus.ACTIVE:
            p.status, p.retired_at, p.retired_by = TemplateStatus.RETIRED, now, actor.user_id
    tid = uuid.uuid4()
    storage_key = f"{actor.organization_id.hex}/templates/{tid.hex}.bin"
    storage.put(storage_key, analysis.image)
    labels = [str(x) for x in meta.get("expected_labels", [])]
    t = ReferenceTemplate(
        id=tid,
        organization_id=actor.organization_id,
        template_key=key,
        version_no=(previous[0].version_no + 1) if previous else 1,
        name=meta["name"],
        document_type=meta["document_type"],
        issuer_name=meta.get("issuer_name"),
        source=meta["source"],
        source_note=meta.get("source_note"),
        status=TemplateStatus.ACTIVE,
        image_storage_key=storage_key,
        image_sha256=hashlib.sha256(analysis.image).hexdigest(),
        sample_sha256=hashlib.sha256(data).hexdigest(),
        sample_content_type=ct,
        image_width=analysis.width,
        image_height=analysis.height,
        regions=list(meta.get("regions", [])),
        expected_labels=labels,
        label_positions=pages.label_positions(data, ct, labels),
        fonts=analysis.fonts,
        created_by=actor.user_id,
    )
    db.add(t)
    db.flush()
    audit.record(db, _event(actor, AuditAction.TEMPLATE_CREATED, t, ip, source=t.source))
    return t


def retire(
    db: Session, actor: Principal, template_id: uuid.UUID, ip: str | None
) -> ReferenceTemplate:
    t = get(db, template_id)
    if t.status != TemplateStatus.ACTIVE:
        raise InvalidStateError("This template version is already retired.")
    t.status, t.retired_at, t.retired_by = TemplateStatus.RETIRED, datetime.now(UTC), actor.user_id
    db.flush()
    audit.record(db, _event(actor, AuditAction.TEMPLATE_RETIRED, t, ip))
    return t


def get(db: Session, template_id: uuid.UUID) -> ReferenceTemplate:
    t = db.get(ReferenceTemplate, template_id)
    if t is None:  # RLS hides other organisations' templates
        raise NotFoundError("Template not found")
    return t


def latest_versions(db: Session, include_retired: bool) -> list[tuple[ReferenceTemplate, int]]:
    """The newest version of each template, with its number of versions."""
    rows = list(
        db.execute(
            select(ReferenceTemplate).order_by(
                ReferenceTemplate.name, ReferenceTemplate.version_no.desc()
            )
        ).scalars()
    )
    counts = dict(
        db.execute(
            select(ReferenceTemplate.template_key, func.count()).group_by(
                ReferenceTemplate.template_key
            )
        ).all()
    )
    out: list[tuple[ReferenceTemplate, int]] = []
    seen: set[uuid.UUID] = set()
    for t in rows:
        if t.template_key in seen:
            continue
        seen.add(t.template_key)
        active = next(
            (
                r
                for r in rows
                if r.template_key == t.template_key and r.status == TemplateStatus.ACTIVE
            ),
            None,
        )
        chosen = active or t
        if include_retired or chosen.status == TemplateStatus.ACTIVE:
            out.append((chosen, int(counts.get(t.template_key, 1))))
    return out


def versions(db: Session, key: uuid.UUID) -> list[ReferenceTemplate]:
    return list(
        db.execute(
            select(ReferenceTemplate)
            .where(ReferenceTemplate.template_key == key)
            .order_by(ReferenceTemplate.version_no.desc())
        ).scalars()
    )


def active_refs(db: Session, storage: Any, document_type: str) -> tuple[TemplateRef, ...]:
    """Active templates for a document type (the caller's organisation, via RLS), for screening.
    Without storage the template images cannot be read, so none are returned."""
    if storage is None:
        return ()
    rows = db.execute(
        select(ReferenceTemplate).where(
            ReferenceTemplate.document_type == document_type,
            ReferenceTemplate.status == TemplateStatus.ACTIVE,
        )
    ).scalars()
    refs = []
    for t in rows:
        image = storage.get(t.image_storage_key)
        if hashlib.sha256(image).hexdigest() != t.image_sha256:
            continue  # stored reference changed: never compare against it
        refs.append(
            TemplateRef(
                id=str(t.id),
                name=t.name,
                version_no=t.version_no,
                issuer_name=t.issuer_name,
                image=image,
                regions=tuple(t.regions),
                expected_labels=tuple(t.expected_labels),
                label_positions=dict(t.label_positions),
                fonts=tuple(t.fonts),
            )
        )
    return tuple(refs)


def image(storage: Any, t: ReferenceTemplate) -> bytes:
    data: bytes = storage.get(t.image_storage_key)
    return data


SOURCES = tuple(s.value for s in TemplateSource)
