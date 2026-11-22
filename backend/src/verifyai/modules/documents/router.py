"""Staff access to candidate-provided information and documents (mounted under staff auth).

* Document metadata: ``cases:read`` (HR can track what has been provided).
* File contents and personal details: ``documents:read`` (analysts, auditors, administrators).

Every access is recorded in the audit log.
"""

from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from verifyai.db.session import get_db
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import AuditAction
from verifyai.modules.candidate_portal import service as portal
from verifyai.modules.candidate_portal.schemas import CandidateSubmission, DocumentOut
from verifyai.modules.documents import service as docs
from verifyai.modules.identity.deps import client_ip, require_permission
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal

router = APIRouter(prefix="/cases/{case_id}", tags=["documents"])

_read_cases = require_permission(Permission.CASES_READ)
_read_documents = require_permission(Permission.DOCUMENTS_READ)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_read_cases),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:  # fmt: skip
    return docs.staff_documents(db, actor, case_id, client_ip(request))


@router.get(
    "/documents/{document_id}/versions/{version_id}/content",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}, "image/png": {}, "image/jpeg": {}}}},
)
def download_version(
    case_id: uuid.UUID, document_id: uuid.UUID, version_id: uuid.UUID, request: Request,
    actor: Principal = Depends(_read_documents), db: Session = Depends(get_db),
) -> Response:  # fmt: skip
    content = docs.staff_download(
        db, actor, case_id, document_id, version_id, client_ip(request),
        request.app.state.document_storage,
    )  # fmt: skip
    ascii_name = content.filename.encode("ascii", "replace").decode().replace('"', "")
    return Response(
        content=content.data,
        media_type=content.content_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(content.filename)}"
            ),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-SHA256": content.sha256,
        },
    )


@router.get("/submission", response_model=CandidateSubmission)
def candidate_submission(
    case_id: uuid.UUID, request: Request, actor: Principal = Depends(_read_documents),
    db: Session = Depends(get_db),
) -> CandidateSubmission:  # fmt: skip
    result = portal.staff_submission(db, case_id)
    audit.record(
        db,
        docs.staff_event(actor, AuditAction.CANDIDATE_SUBMISSION_VIEWED, case_id,
                         client_ip(request)),
    )  # fmt: skip
    return result
