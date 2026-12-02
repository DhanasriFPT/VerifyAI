"""Candidate portal API (``/candidate``).

Only ``POST /candidate/invitations/accept`` is public (it takes the single-use token in the body,
so the token never appears in a URL path or access log). Every other route requires a candidate
session for exactly one case, plus the CSRF header on unsafe methods.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from verifyai.core.config import Settings
from verifyai.core.errors import AppError, UnprocessableError
from verifyai.db.session import get_db
from verifyai.modules.candidate_portal import service as svc
from verifyai.modules.candidate_portal.auth import CandidateAuthService, CandidatePrincipal
from verifyai.modules.candidate_portal.deps import current_candidate, get_candidate_auth
from verifyai.modules.candidate_portal.schemas import (
    AcceptInvitationRequest,
    CandidateOverview,
    ConsentNoticeOut,
    ConsentOut,
    ConsentRequest,
    DocumentFields,
    DocumentOut,
    EducationIn,
    EducationOut,
    EmploymentIn,
    EmploymentOut,
    InvitationStatusOut,
    ProfileIn,
    ProfileOut,
    RecordReviewIn,
)
from verifyai.modules.discrepancies import review
from verifyai.modules.discrepancies.review_schemas import (
    CandidateClarificationOut,
    ClarificationResponseIn,
)
from verifyai.modules.documents import service as docs
from verifyai.modules.identity.deps import client_ip, get_settings_dep

public_router = APIRouter(prefix="/candidate", tags=["candidate-portal"])
router = APIRouter(prefix="/candidate", tags=["candidate-portal"])

_cand = Depends(current_candidate)
_db = Depends(get_db)
_settings = Depends(get_settings_dep)
SESSION_COOKIE_PATH = "/api/v1/candidate"


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


# --- session ---------------------------------------------------------------------------------


@public_router.post("/invitations/status", response_model=InvitationStatusOut)
def invitation_status(
    body: AcceptInvitationRequest,
    request: Request,
    service: CandidateAuthService = Depends(get_candidate_auth),
) -> InvitationStatusOut:
    """Check a link before the candidate continues. The token is in the body (never in a URL
    path or access log). Nothing is returned that identifies the candidate or the case."""
    c = service.check(body.token, client_ip(request))
    return InvitationStatusOut(
        state=c.state.upper(), message=c.message, organization_name=c.organization_name,
        expires_at=c.expires_at,
    )  # fmt: skip


@public_router.post("/invitations/accept", response_model=CandidateOverview)
def accept_invitation(
    body: AcceptInvitationRequest,
    request: Request,
    response: Response,
    service: CandidateAuthService = Depends(get_candidate_auth),
    settings: Settings = _settings,
    db: Session = _db,
) -> CandidateOverview:
    issued = service.accept(body.token, client_ip(request), _ua(request))
    response.set_cookie(
        settings.candidate_session_cookie_name, issued.session_token,
        max_age=issued.max_age_seconds, httponly=True, secure=settings.cookie_secure,
        samesite="strict", path=SESSION_COOKIE_PATH,
    )  # fmt: skip
    response.set_cookie(
        settings.candidate_csrf_cookie_name, issued.csrf_token,
        max_age=issued.max_age_seconds, httponly=False, secure=settings.cookie_secure,
        samesite="strict", path="/",
    )  # fmt: skip
    return svc.overview(db, issued.principal, settings)


@router.get("/me", response_model=CandidateOverview)
def me(p: CandidatePrincipal = _cand, db: Session = _db, settings: Settings = _settings) -> Any:
    return svc.overview(db, p, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    p: CandidatePrincipal = _cand,
    service: CandidateAuthService = Depends(get_candidate_auth),
    settings: Settings = _settings,
) -> Response:
    service.logout(p, client_ip(request))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(settings.candidate_session_cookie_name, path=SESSION_COOKIE_PATH)
    response.delete_cookie(settings.candidate_csrf_cookie_name, path="/")
    return response


# --- consent ---------------------------------------------------------------------------------


@router.get("/consent/notice", response_model=ConsentNoticeOut)
def consent_notice(p: CandidatePrincipal = _cand, db: Session = _db) -> ConsentNoticeOut:
    return svc.notice(db, p)


@router.post("/consent", response_model=ConsentOut, status_code=status.HTTP_201_CREATED)
def give_consent(
    body: ConsentRequest, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> ConsentOut:
    return svc.give_consent(db, p, body, client_ip(request), _ua(request))


@router.post("/consent/withdraw", response_model=ConsentOut)
def withdraw_consent(request: Request, p: CandidatePrincipal = _cand, db: Session = _db) -> Any:
    return svc.withdraw_consent(db, p, client_ip(request))


# --- personal information --------------------------------------------------------------------


@router.get("/profile", response_model=ProfileOut | None)
def get_profile(p: CandidatePrincipal = _cand, db: Session = _db) -> ProfileOut | None:
    return svc.get_profile(db, p)


@router.put("/profile", response_model=ProfileOut)
def save_profile(
    body: ProfileIn, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> ProfileOut:
    return svc.save_profile(db, p, body, client_ip(request))


# --- employment ------------------------------------------------------------------------------


@router.get("/employments", response_model=list[EmploymentOut])
def list_employments(p: CandidatePrincipal = _cand, db: Session = _db) -> list[EmploymentOut]:
    return svc.list_employments(db, p)


@router.post("/employments", response_model=EmploymentOut, status_code=status.HTTP_201_CREATED)
def add_employment(
    body: EmploymentIn, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> EmploymentOut:
    return svc.add_employment(db, p, body, client_ip(request))


@router.put("/employments/{employment_id}", response_model=EmploymentOut)
def update_employment(
    employment_id: uuid.UUID, body: EmploymentIn, request: Request,
    p: CandidatePrincipal = _cand, db: Session = _db,
) -> EmploymentOut:  # fmt: skip
    return svc.update_employment(db, p, employment_id, body, client_ip(request))


@router.delete("/employments/{employment_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_employment(
    employment_id: uuid.UUID, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> Response:
    svc.remove_employment(db, p, employment_id, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- education -------------------------------------------------------------------------------


@router.get("/educations", response_model=list[EducationOut])
def list_educations(p: CandidatePrincipal = _cand, db: Session = _db) -> list[EducationOut]:
    return svc.list_educations(db, p)


@router.post("/educations", response_model=EducationOut, status_code=status.HTTP_201_CREATED)
def add_education(
    body: EducationIn, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> EducationOut:
    return svc.add_education(db, p, body, client_ip(request))


@router.put("/educations/{education_id}", response_model=EducationOut)
def update_education(
    education_id: uuid.UUID, body: EducationIn, request: Request,
    p: CandidatePrincipal = _cand, db: Session = _db,
) -> EducationOut:  # fmt: skip
    return svc.update_education(db, p, education_id, body, client_ip(request))


@router.delete("/educations/{education_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_education(
    education_id: uuid.UUID, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> Response:
    svc.remove_education(db, p, education_id, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- completion & submission -----------------------------------------------------------------


@router.post("/record-review", response_model=CandidateOverview)
def review_record(
    body: RecordReviewIn, request: Request, p: CandidatePrincipal = _cand, db: Session = _db,
    settings: Settings = _settings,
) -> CandidateOverview:  # fmt: skip
    """Confirm the details HR holds about you, or tell HR what is wrong."""
    return svc.review_record(db, p, body, client_ip(request), settings)


@router.post("/information/complete", response_model=CandidateOverview)
def complete_information(
    request: Request, p: CandidatePrincipal = _cand, db: Session = _db,
    settings: Settings = _settings,
) -> CandidateOverview:  # fmt: skip
    return svc.complete_information(db, p, client_ip(request), settings)


@router.post("/submit", response_model=CandidateOverview)
def submit(
    request: Request, background: BackgroundTasks, p: CandidatePrincipal = _cand,
    db: Session = _db, settings: Settings = _settings,
) -> CandidateOverview:  # fmt: skip
    result = svc.submit(db, p, client_ip(request), settings)
    if settings.process_documents_inline:
        # Commit first: the job runs in its own transaction and must see the queued case (and
        # must not wait on this request's row and audit-chain locks).
        db.commit()
        from verifyai.modules.intelligence.pipeline import process_case
        from verifyai.modules.intelligence.router import processing_deps

        background.add_task(process_case, processing_deps(request), p.organization_id, p.case_id)
    return result


# --- documents -------------------------------------------------------------------------------

_MULTIPART_OVERHEAD = 64 * 1024
_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "document_type": {"type": "string"},
                        "employment_id": {"type": "string", "format": "uuid"},
                        "education_id": {"type": "string", "format": "uuid"},
                    },
                }
            }
        },
    }
}


class _UploadFramingError(AppError):
    code, title = "upload_rejected", "The file was not accepted"

    def __init__(self, status_code: int, reason: str, message: str) -> None:
        super().__init__(message, extra={"reason": reason})
        self.status_code = status_code


async def _read_upload(
    request: Request, settings: Settings, allowed_fields: frozenset[str]
) -> tuple[dict[str, str], docs.IncomingFile]:
    """Parse a single-file multipart upload with strict limits.

    Unknown form fields are rejected (nothing beyond the listed fields can be submitted), and the
    request size is checked before the body is read.
    """
    length = request.headers.get("content-length")
    if length is None or not length.isdigit():
        raise _UploadFramingError(411, "length_required", "The upload size must be provided.")
    if int(length) > settings.document_max_bytes + _MULTIPART_OVERHEAD:
        mb = settings.document_max_bytes // (1024 * 1024)
        raise _UploadFramingError(413, "file_too_large", f"The file is larger than {mb} MB.")
    if not request.headers.get("content-type", "").startswith("multipart/form-data"):
        raise _UploadFramingError(415, "unsupported_media_type", "Send the file as form data.")

    form = await request.form(max_files=1, max_fields=len(allowed_fields) + 1)
    try:
        unexpected = sorted(set(form.keys()) - allowed_fields - {"file"})
        if unexpected:
            raise UnprocessableError(
                "The upload contains fields that are not accepted.", extra={"fields": unexpected}
            )
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise UnprocessableError("Choose a file to upload.", extra={"field": "file"})
        data = await upload.read(settings.document_max_bytes + 1)
        fields = {k: v for k, v in form.items() if k != "file" and isinstance(v, str) and v}
        return fields, docs.IncomingFile(upload.filename, upload.content_type, data)
    finally:
        await form.close()


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(p: CandidatePrincipal = _cand, db: Session = _db) -> list[DocumentOut]:
    return docs.candidate_documents(db, p)


@router.post(
    "/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=_UPLOAD_BODY,
)
async def upload_document(
    request: Request,
    p: CandidatePrincipal = _cand,
    db: Session = _db,
    settings: Settings = _settings,
) -> DocumentOut:
    raw, incoming = await _read_upload(
        request, settings, frozenset({"document_type", "employment_id", "education_id"})
    )
    try:
        fields = DocumentFields.model_validate(raw)
    except ValidationError as exc:
        raise UnprocessableError(
            "Check the document details.",
            extra={"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]},
        ) from exc
    state = request.app.state
    return await run_in_threadpool(
        docs.upload_document, db, p, fields, incoming, client_ip(request), settings,
        state.malware_scanner, state.document_storage,
    )  # fmt: skip


@router.post(
    "/documents/{document_id}/versions",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=_UPLOAD_BODY,
)
async def add_document_version(
    document_id: uuid.UUID,
    request: Request,
    p: CandidatePrincipal = _cand,
    db: Session = _db,
    settings: Settings = _settings,
) -> DocumentOut:
    _, incoming = await _read_upload(request, settings, frozenset())
    state = request.app.state
    return await run_in_threadpool(
        docs.add_version, db, p, document_id, incoming, client_ip(request), settings,
        state.malware_scanner, state.document_storage,
    )  # fmt: skip


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(
    document_id: uuid.UUID, request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> Response:
    docs.remove_document(db, p, document_id, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- clarification (Milestone 6) -------------------------------------------------------------


@router.get("/clarifications", response_model=list[CandidateClarificationOut])
def list_clarifications(
    request: Request, p: CandidatePrincipal = _cand, db: Session = _db
) -> list[CandidateClarificationOut]:
    """The analyst's questions to the candidate (no internal review data)."""
    return review.candidate_clarifications(db, p, client_ip(request))


@router.post(
    "/clarifications/documents",
    response_model=list[CandidateClarificationOut],
    status_code=status.HTTP_201_CREATED,
    openapi_extra=_UPLOAD_BODY,
)
async def upload_additional_evidence(
    request: Request,
    p: CandidatePrincipal = _cand,
    db: Session = _db,
    settings: Settings = _settings,
) -> list[CandidateClarificationOut]:
    raw, incoming = await _read_upload(
        request, settings, frozenset({"document_type", "employment_id", "education_id"})
    )
    try:
        fields = DocumentFields.model_validate(raw)
    except ValidationError as exc:
        raise UnprocessableError(
            "Check the document details.",
            extra={"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]},
        ) from exc
    state = request.app.state
    return await run_in_threadpool(
        review.upload_additional_evidence, db, p, fields, incoming, client_ip(request), settings,
        state.malware_scanner, state.document_storage,
    )  # fmt: skip


@router.post("/clarifications/response", response_model=list[CandidateClarificationOut])
def respond_to_clarification(
    body: ClarificationResponseIn, request: Request, p: CandidatePrincipal = _cand,
    db: Session = _db,
) -> list[CandidateClarificationOut]:  # fmt: skip
    """Send the response; the case returns to the analyst."""
    return review.respond(db, p, body.response_text, client_ip(request))
