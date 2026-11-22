"""RFC 7807 problem-details error handling."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from verifyai.core.logging import request_id_var

logger = logging.getLogger("verifyai.errors")

PROBLEM_JSON = "application/problem+json"


class AppError(Exception):
    """Domain error rendered as a problem-details response."""

    status_code = 400
    code = "bad_request"
    title = "Bad request"

    def __init__(self, detail: str | None = None, *, extra: dict[str, Any] | None = None):
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extra = extra or {}


class NotAuthenticatedError(AppError):
    status_code, code, title = 401, "not_authenticated", "Authentication required"


class InvalidCredentialsError(AppError):
    status_code, code, title = 401, "invalid_credentials", "Invalid email or password"


class PermissionDeniedError(AppError):
    status_code, code, title = 403, "permission_denied", "You do not have permission"


class CsrfError(AppError):
    status_code, code, title = 403, "csrf_failed", "CSRF validation failed"


class NotFoundError(AppError):
    status_code, code, title = 404, "not_found", "Resource not found"


class ConflictError(AppError):
    status_code, code, title = 409, "conflict", "Conflict"


class UnprocessableError(AppError):
    status_code, code, title = 422, "unprocessable", "The request could not be processed"


class InvalidStateError(AppError):
    status_code, code, title = (
        409,
        "invalid_state",
        "This action is not allowed in the current state",
    )


class TooManyRequestsError(AppError):
    status_code, code, title = 429, "too_many_requests", "Too many attempts. Try again later."


def problem(
    status: int, code: str, title: str, detail: str | None, request: Request, **extra: Any
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"urn:verifyai:problem:{code}",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "request_id": request_id_var.get(),
    }
    body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return problem(exc.status_code, exc.code, exc.title, exc.detail, request, **exc.extra)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return problem(exc.status_code, code, str(exc.detail), None, request)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo submitted input values back (they may contain PII or passwords).
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return problem(422, "validation_error", "Validation failed", None, request, errors=errors)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", extra={"path": request.url.path})
        return problem(500, "internal_error", "Internal server error", None, request)
