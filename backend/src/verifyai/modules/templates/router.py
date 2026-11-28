"""Staff API for internal reference templates (Admin and BGV Analyst manage; Auditor reads)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from verifyai.core.config import Settings
from verifyai.core.errors import UnprocessableError
from verifyai.db.session import get_db
from verifyai.modules.cases.domain import EVIDENCE_CATALOGUE, EvidenceType
from verifyai.modules.identity.deps import client_ip, get_settings_dep, require_permission
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.screening.template_compare import REGION_KINDS
from verifyai.modules.templates import service
from verifyai.modules.templates.models import SOURCE_LABEL, ReferenceTemplate, TemplateSource

router = APIRouter(prefix="/templates", tags=["reference-templates"])

_read = require_permission(Permission.TEMPLATES_READ)
_manage = require_permission(Permission.TEMPLATES_MANAGE)
_MULTIPART_OVERHEAD = 64 * 1024

RegionKind = Literal["LOGO", "LABEL", "FIELD", "STAMP", "SIGNATURE", "QR_CODE", "OTHER"]
assert set(REGION_KINDS) == set(RegionKind.__args__)  # type: ignore[attr-defined]


class RegionIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    kind: RegionKind
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0.005, le=1)
    h: float = Field(gt=0.005, le=1)

    @model_validator(mode="after")
    def _inside(self) -> RegionIn:
        if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError("The area must lie inside the page.")
        return self


class TemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    document_type: EvidenceType
    issuer_name: str | None = Field(None, max_length=160)
    source: TemplateSource
    source_note: str | None = Field(None, max_length=1000)
    not_from_government_source: bool = Field(
        description="Confirms the sample was not obtained from a government website or system."
    )
    regions: list[RegionIn] = Field(default_factory=list, max_length=30)
    expected_labels: list[str] = Field(default_factory=list, max_length=40)
    template_key: uuid.UUID | None = None

    @field_validator("expected_labels")
    @classmethod
    def _labels(cls, v: list[str]) -> list[str]:
        out = [s.strip() for s in v if s.strip()]
        if any(len(s) > 60 for s in out):
            raise ValueError("Each label can be at most 60 characters.")
        return list(dict.fromkeys(out))

    @model_validator(mode="after")
    def _attested(self) -> TemplateIn:
        if not self.not_from_government_source:
            raise ValueError(
                "Templates must not be obtained from government websites or systems. Confirm "
                "the sample's source."
            )
        return self


class RegionOut(BaseModel):
    label: str
    kind: str
    x: float
    y: float
    w: float
    h: float


class TemplateOut(BaseModel):
    id: uuid.UUID
    template_key: uuid.UUID
    version_no: int
    version_count: int = 1
    name: str
    document_type: str
    document_label: str
    issuer_name: str | None
    source: str
    source_label: str
    source_note: str | None
    status: str
    image_url: str
    image_width: int
    image_height: int
    regions: list[RegionOut]
    expected_labels: list[str]
    fonts: list[str]
    created_by_name: str | None
    created_at: datetime
    retired_at: datetime | None


class TemplateDetailOut(TemplateOut):
    versions: list[TemplateOut]


class SampleAnalysisOut(BaseModel):
    image_data_url: str
    width: int
    height: int
    has_text_layer: bool
    suggested_labels: list[str]
    fonts: list[str]
    suggested_regions: list[RegionOut]


def _names(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    from sqlalchemy import select

    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all())


def _out(t: ReferenceTemplate, names: dict[uuid.UUID, str], count: int = 1) -> TemplateOut:
    try:
        label = EVIDENCE_CATALOGUE[EvidenceType(t.document_type)][1]
    except ValueError:
        label = t.document_type
    return TemplateOut(
        id=t.id,
        template_key=t.template_key,
        version_no=t.version_no,
        version_count=count,
        name=t.name,
        document_type=t.document_type,
        document_label=label,
        issuer_name=t.issuer_name,
        source=t.source,
        source_label=SOURCE_LABEL[TemplateSource(t.source)],
        source_note=t.source_note,
        status=t.status,
        image_url=f"/api/v1/templates/{t.id}/image",
        image_width=t.image_width,
        image_height=t.image_height,
        regions=[RegionOut(**r) for r in t.regions],
        expected_labels=list(t.expected_labels),
        fonts=list(t.fonts),
        created_by_name=names.get(t.created_by),
        created_at=t.created_at,
        retired_at=t.retired_at,
    )


async def _upload(
    request: Request, settings: Settings, fields: frozenset[str]
) -> tuple[dict[str, str], UploadFile, bytes]:
    length = request.headers.get("content-length")
    if length is None or not length.isdigit():
        raise UnprocessableError("The upload size must be provided.")
    if int(length) > settings.document_max_bytes + _MULTIPART_OVERHEAD:
        raise UnprocessableError(
            f"The file is larger than {settings.document_max_bytes // (1024 * 1024)} MB."
        )
    if not request.headers.get("content-type", "").startswith("multipart/form-data"):
        raise UnprocessableError("Send the sample as form data.")
    form = await request.form(max_files=1, max_fields=len(fields) + 1)
    try:
        unexpected = sorted(set(form.keys()) - fields - {"file"})
        if unexpected:
            raise UnprocessableError(
                "The upload contains fields that are not accepted.", extra={"fields": unexpected}
            )
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise UnprocessableError("Choose a sample file.", extra={"field": "file"})
        data = await upload.read(settings.document_max_bytes + 1)
        values = {k: v for k, v in form.items() if k != "file" and isinstance(v, str)}
        return values, upload, data
    finally:
        await form.close()


@router.get("", response_model=list[TemplateOut])
def list_templates(
    include_retired: bool = False, actor: Principal = Depends(_read), db: Session = Depends(get_db)
) -> list[TemplateOut]:
    rows = service.latest_versions(db, include_retired)
    names = _names(db, {t.created_by for t, _ in rows})
    return [_out(t, names, n) for t, n in rows]


@router.post(
    "/analyze",
    response_model=SampleAnalysisOut,
    openapi_extra={"requestBody": {"content": {"multipart/form-data": {}}}},
)
async def analyze_sample(
    request: Request,
    actor: Principal = Depends(_manage),
    settings: Settings = Depends(get_settings_dep),
) -> SampleAnalysisOut:
    """Page image and suggestions for a sample. Nothing is stored."""
    _, upload, data = await _upload(request, settings, frozenset())
    result = service.analyze_upload(
        upload.filename, upload.content_type, data, settings.document_max_bytes
    )
    return SampleAnalysisOut(**result)


@router.post(
    "",
    response_model=TemplateDetailOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={"requestBody": {"content": {"multipart/form-data": {}}}},
)
async def create_template(
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TemplateDetailOut:
    """Create a template, or a new version (``template_key``), from a sample file plus a JSON
    ``metadata`` field."""
    values, upload, data = await _upload(request, settings, frozenset({"metadata"}))
    try:
        meta = TemplateIn.model_validate(json.loads(values.get("metadata") or "{}"))
    except (ValueError, ValidationError) as exc:
        errors = (
            exc.errors(include_url=False, include_context=False)
            if isinstance(exc, ValidationError)
            else []
        )
        msg = (
            errors[0]["msg"].removeprefix("Value error, ")
            if errors
            else "The template details are not valid."
        )
        raise UnprocessableError(msg, extra={"errors": [e.get("loc") for e in errors]}) from exc
    payload: dict[str, Any] = meta.model_dump(mode="json")
    payload["template_key"] = meta.template_key
    t = service.create(
        db,
        request.app.state.document_storage,
        actor,
        payload,
        upload.filename,
        upload.content_type,
        data,
        settings.document_max_bytes,
        client_ip(request),
    )
    return _detail(db, t)


def _detail(db: Session, t: ReferenceTemplate) -> TemplateDetailOut:
    all_versions = service.versions(db, t.template_key)
    names = _names(db, {v.created_by for v in all_versions})
    base = _out(t, names, len(all_versions))
    return TemplateDetailOut(
        **base.model_dump(), versions=[_out(v, names, len(all_versions)) for v in all_versions]
    )


@router.get("/{template_id}", response_model=TemplateDetailOut)
def get_template(
    template_id: uuid.UUID, actor: Principal = Depends(_read), db: Session = Depends(get_db)
) -> TemplateDetailOut:
    return _detail(db, service.get(db, template_id))


@router.post("/{template_id}/retire", response_model=TemplateDetailOut)
def retire_template(
    template_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(_manage),
    db: Session = Depends(get_db),
) -> TemplateDetailOut:
    return _detail(db, service.retire(db, actor, template_id, client_ip(request)))


@router.get("/{template_id}/image", response_class=Response)
def template_image(
    template_id: uuid.UUID,
    request: Request,
    actor: Principal = Depends(_read),
    db: Session = Depends(get_db),
) -> Response:
    t = service.get(db, template_id)
    return Response(
        content=service.image(request.app.state.document_storage, t),
        media_type="image/png",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
