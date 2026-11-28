"""Application errors and the handlers that turn them into HTTP responses.

WHY THIS FILE EXISTS
--------------------
Without this, every endpoint invents its own error format:

    {"detail": "not found"}   in one place
    {"error": "..."}          in another
    a raw HTML page           from Starlette's default handler

The frontend then cannot write a single error path. Here we define ONE envelope
(`{"error": {...}}`), ONE place that builds it, and ONE place that decides which
exception becomes which status code.

THREE THINGS THIS FILE GUARANTEES
1. Stable, machine-readable `code` (e.g. "not_found", "validation_error").
2. A `request_id` in every error, so a user can quote it and you can find the
   exact log line.
3. Internal details never leak: unexpected exceptions are logged in full and
   returned as a generic 500.

KANNADA: ಎಲ್ಲಾ errors ಒಂದೇ ರೂಪದಲ್ಲಿ ಹೋಗಬೇಕು. ಒಳಗಿನ ವಿವರ (stack trace,
database password) ಬಳಕೆದಾರನಿಗೆ ಕಾಣಬಾರದು - ಲಾಗ್‌ನಲ್ಲಿ ಮಾತ್ರ ಇರಬೇಕು.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger
from app.schemas.common import ErrorBody, ErrorResponse

logger = get_logger(__name__)


class AppError(Exception):
    """Base class for expected, deliberate failures.

    Raising this is how a service says "this is a known problem with a known
    status code" - as opposed to a bug, which becomes a 500.
    """

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Any | None = None,
        code: str | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.details = details
        self.headers = headers
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        super().__init__(self.message)


class NotFoundError(AppError):
    """404 - the thing being asked for does not exist."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    message = "The requested resource was not found."


class ConflictError(AppError):
    """409 - the request is valid but clashes with current state (duplicate name)."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"
    message = "The request conflicts with the current state."


class UnauthorizedError(AppError):
    """401 - we do not know who you are (missing, expired or revoked token).

    The `WWW-Authenticate` header is part of the HTTP spec for 401 and tells the
    client which scheme to use. Omitting it makes a 401 look like a generic error
    to some HTTP libraries and proxies.
    """

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "unauthorized"
    message = "Authentication credentials were not provided or are invalid."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: Any | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            details=details,
            headers={"WWW-Authenticate": "Bearer"},
        )


class ForbiddenError(AppError):
    """403 - we know who you are, but this role may not do this."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"
    message = "You do not have permission to perform this action."


class DatabaseUnavailableError(AppError):
    """503 - the database is down or unreachable.

    503 (not 500) is deliberate: it tells a load balancer or client "try again
    shortly", which is true, instead of "this request will always fail".
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "database_unavailable"
    message = "The database is currently unavailable. Please try again shortly."


class FileValidationError(AppError):
    """422 - the request is understood but the file itself is not acceptable.

    Distinct from the 422 that Pydantic raises for a malformed JSON body: that has
    code `validation_error` and a per-field `details` list, this has code
    `invalid_file` and a `details` object naming the rule that failed. A client can
    therefore tell "you sent a bad request" from "you sent a file we refuse to store".
    """

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_file"
    message = "The uploaded file is not acceptable."


class PayloadTooLargeError(AppError):
    """413 - the body exceeds the configured limit.

    413, not 422: the request is well-formed, it is simply too big. Clients (and
    reverse proxies) handle 413 as "do not retry unchanged".
    """

    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "file_too_large"
    message = "The uploaded file is too large."


class StorageUnavailableError(AppError):
    """503 - the storage layer (disk today, S3 tomorrow) could not complete the write.

    503 rather than 500: nothing is corrupt and a retry may well succeed, which is
    exactly what this status tells a client or a load balancer.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "storage_unavailable"
    message = "File storage is currently unavailable. Please try again shortly."


# Starlette status code -> stable error code used in the response body.
_STATUS_CODES: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "bad_request",
    status.HTTP_401_UNAUTHORIZED: "unauthorized",
    status.HTTP_403_FORBIDDEN: "forbidden",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
    status.HTTP_409_CONFLICT: "conflict",
    status.HTTP_413_CONTENT_TOO_LARGE: "file_too_large",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "validation_error",
    status.HTTP_429_TOO_MANY_REQUESTS: "rate_limited",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "internal_error",
    status.HTTP_503_SERVICE_UNAVAILABLE: "service_unavailable",
}


def _request_id(request: Request) -> str | None:
    """Read the id set by RequestContextMiddleware, if present."""
    return getattr(request.state, "request_id", None)


def error_response(
    *,
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Any | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build the single error envelope used everywhere in the API."""
    payload = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            details=details,
            request_id=_request_id(request),
            timestamp=datetime.now(UTC),
        )
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the four handlers. Called once from main.create_app()."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        # Expected failure: log at warning level, no stack trace needed.
        logger.warning(
            "app_error code=%s status=%s path=%s message=%s",
            exc.code, exc.status_code, request.url.path, exc.message,
        )
        return error_response(
            request=request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        # Raised by FastAPI/Starlette itself: unknown route (404),
        # wrong method (405), HTTPException in a dependency, etc.
        code = _STATUS_CODES.get(exc.status_code, "http_error")
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return error_response(
            request=request,
            status_code=exc.status_code,
            code=code,
            message=detail,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # 422: the request reached us but the data is wrong (e.g. ?include_details=maybe).
        # Flatten Pydantic's structure into a small, UI-friendly list.
        details = [
            {
                "field": ".".join(str(part) for part in error.get("loc", ())),
                "message": error.get("msg", "invalid value"),
                "type": error.get("type", "value_error"),
            }
            for error in exc.errors()
        ]
        logger.info("validation_error path=%s fields=%s", request.url.path, len(details))
        return error_response(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="validation_error",
            message="Request validation failed.",
            details=details,
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_database_error(
        request: Request, exc: SQLAlchemyError
    ) -> JSONResponse:
        # Any SQLAlchemy failure that reached this point (connection lost, syntax
        # error, constraint violation nobody handled) is a server-side problem.
        # The driver message can contain SQL, table names and even bound values,
        # so it is logged and never returned.
        logger.exception("database_error path=%s", request.url.path)
        return error_response(
            request=request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
            message="A database error occurred. The details have been logged.",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # A bug. Log everything for us, return nothing revealing to the client.
        logger.exception("unhandled_exception path=%s", request.url.path)
        return error_response(
            request=request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_error",
            message="An unexpected error occurred. Quote the request_id to support.",
        )
