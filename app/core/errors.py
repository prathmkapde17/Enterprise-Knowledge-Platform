"""RFC 9457-style error contracts and FastAPI exception handlers."""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base structured application error mapped to RFC 9457 JSON."""

    status_code: int = 500
    title: str = "Internal server error"
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        detail: str,
        *,
        status_code: int | None = None,
        title: str | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code
        if title is not None:
            self.title = title
        if code is not None:
            self.code = code


class AuthenticationError(AppError):
    status_code = 401
    title = "Authentication required"
    code = "UNAUTHORIZED"


class PermissionDeniedError(AppError):
    status_code = 403
    title = "Permission denied"
    code = "FORBIDDEN"


class NotFoundError(AppError):
    status_code = 404
    title = "Resource not found"
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    title = "Conflict"
    code = "CONFLICT"


class PayloadTooLargeError(AppError):
    status_code = 413
    title = "Payload too large"
    code = "PAYLOAD_TOO_LARGE"


class UnsupportedMediaError(AppError):
    status_code = 415
    title = "Unsupported media type"
    code = "UNSUPPORTED_MEDIA_TYPE"


class ValidationProblemError(AppError):
    status_code = 422
    title = "Validation error"
    code = "VALIDATION_ERROR"


class RateLimitError(AppError):
    status_code = 429
    title = "Rate limit exceeded"
    code = "RATE_LIMITED"


class ServiceUnavailableError(AppError):
    status_code = 503
    title = "Service unavailable"
    code = "SERVICE_UNAVAILABLE"


class BadGatewayError(AppError):
    status_code = 502
    title = "Upstream gateway error"
    code = "UPSTREAM_ERROR"


def problem_payload(
    *,
    status: int,
    title: str,
    detail: str,
    code: str,
    request_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": request_id or "",
    }
    if extra:
        body.update(extra)
    return body


def _get_request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=problem_payload(
                status=exc.status_code,
                title=exc.title,
                detail=exc.detail,
                code=exc.code,
                request_id=_get_request_id(request),
            ),
        )

    @app.exception_handler(HTTPException)
    async def _handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return JSONResponse(
            status_code=exc.status_code,
            content=problem_payload(
                status=exc.status_code,
                title="HTTP error",
                detail=detail,
                code=f"HTTP_{exc.status_code}",
                request_id=_get_request_id(request),
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=problem_payload(
                status=422,
                title="Request validation error",
                detail="One or more request fields failed validation.",
                code="VALIDATION_ERROR",
                request_id=_get_request_id(request),
                extra={"errors": exc.errors()},
            ),
        )
