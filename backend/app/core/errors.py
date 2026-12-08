"""Typed exceptions that serialise to RFC 7807 problem+json.

Every error the API emits goes through here, so the frontend can branch on
``type`` rather than parsing prose.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_JSON = "application/problem+json"


class AttestError(Exception):
    """Base class. ``type`` is the stable machine-readable discriminator."""

    type: str = "internal_error"
    title: str = "Something went wrong"
    status: int = 500

    def __init__(
        self,
        detail: str | None = None,
        *,
        errors: dict[str, Any] | None = None,
        title: str | None = None,
    ) -> None:
        self.detail = detail or self.title
        self.errors = errors or {}
        if title:
            self.title = title
        super().__init__(self.detail)

    def to_problem(self, instance: str | None = None) -> dict[str, Any]:
        problem: dict[str, Any] = {
            "type": self.type,
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "errors": self.errors,
        }
        if instance:
            problem["instance"] = instance
        return problem


class ValidationError(AttestError):
    type = "validation_error"
    title = "The request could not be processed"
    status = 422


class NotFoundError(AttestError):
    """Also raised for cross-org access.

    A user in org A must not be able to distinguish "this document does not
    exist" from "this document belongs to someone else" — 404 for both.
    """

    type = "not_found"
    title = "Not found"
    status = 404


class AuthError(AttestError):
    type = "unauthenticated"
    title = "Sign in to continue"
    status = 401


class ForbiddenError(AttestError):
    type = "forbidden"
    title = "Your role does not permit this"
    status = 403


class ConflictError(AttestError):
    type = "conflict"
    title = "That conflicts with the current state"
    status = 409


class PayloadTooLargeError(AttestError):
    type = "payload_too_large"
    title = "That file is too large"
    status = 413


class UnsupportedMediaTypeError(AttestError):
    type = "unsupported_media_type"
    title = "That file type is not supported"
    status = 415


class ServiceUnavailableError(AttestError):
    type = "service_unavailable"
    title = "A dependency is unavailable"
    status = 503


class PipelineError(AttestError):
    """Raised inside the pipeline. ``detail`` becomes ``documents.failure_reason``
    and is shown verbatim to the reviewer, so it must be written for a human."""

    type = "pipeline_error"
    title = "This document could not be processed"
    status = 500


def install_error_handlers(app: FastAPI) -> None:
    from app.core.logging import get_logger

    log = get_logger(__name__)

    @app.exception_handler(AttestError)
    async def _attest(request: Request, exc: AttestError) -> JSONResponse:
        if exc.status >= 500:
            log.error("request_failed", error_type=exc.type, detail=exc.detail, exc_info=exc)
        return JSONResponse(
            status_code=exc.status,
            content=exc.to_problem(str(request.url.path)),
            media_type=PROBLEM_JSON,
        )

    @app.exception_handler(RequestValidationError)
    async def _pydantic(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors: dict[str, list[str]] = {}
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"] if p not in ("body", "query"))
            errors.setdefault(loc or "body", []).append(err["msg"])
        problem = ValidationError(
            "Some values in the request were not accepted.", errors=errors
        ).to_problem(str(request.url.path))
        return JSONResponse(status_code=422, content=problem, media_type=PROBLEM_JSON)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        mapped = {
            401: AuthError,
            403: ForbiddenError,
            404: NotFoundError,
            409: ConflictError,
            413: PayloadTooLargeError,
            415: UnsupportedMediaTypeError,
        }.get(exc.status_code, AttestError)
        err = mapped(str(exc.detail))
        err.status = exc.status_code
        return JSONResponse(
            status_code=exc.status_code,
            content=err.to_problem(str(request.url.path)),
            media_type=PROBLEM_JSON,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_exception", path=str(request.url.path), exc_info=exc)
        problem = AttestError("An unexpected error occurred.").to_problem(str(request.url.path))
        return JSONResponse(status_code=500, content=problem, media_type=PROBLEM_JSON)
