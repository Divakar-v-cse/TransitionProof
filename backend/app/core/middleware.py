"""Request context middleware: one id and one log line per HTTP request.

WHY THIS FILE EXISTS
--------------------
When a user says "it failed at 14:32", you need to find that request among
thousands of log lines. A request id solves it:

  * every request gets an id (or reuses the caller's `X-Request-ID`);
  * the id is put on the response, so the user can quote it;
  * the same id appears in the error body and in the log line.

This is also the first piece of real observability: method, path, status and
duration for every request, which is exactly what CloudWatch metrics are built on
in Phase 15.

KANNADA: ಪ್ರತಿ request ಗೆ ಒಂದು ಚೀಟಿ ಸಂಖ್ಯೆ (request id). ಆ ಸಂಖ್ಯೆಯನ್ನು response
ಮತ್ತು log ಎರಡರಲ್ಲೂ ಹಾಕುತ್ತೇವೆ. ನಂತರ "ಈ request ಏಕೆ fail ಆಯ್ತು?" ಎಂದು ನಿಖರವಾಗಿ
ಹುಡುಕಬಹುದು.
"""

from __future__ import annotations

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import get_logger, log_context

logger = get_logger("app.request")

REQUEST_ID_HEADER = "X-Request-ID"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach a request id and log one structured line per request.

    The id lives in two places on purpose: `request.state` for code inside the
    request (the error envelope reads it), and the logging context for every log
    line written while the request is running. Handlers deeper in the stack add
    `user_id` and `project_id` with `bind_log_context`; this middleware does not need
    to know they exist - the formatter prints whatever is in the context.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Reuse the caller's id when a gateway/proxy already set one, so traces
        # stay connected end to end. Otherwise generate a short random id.
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        started = time.perf_counter()

        # One fresh context per request: it is reset when this block exits, so an
        # id from request A can never appear on a line written by request B.
        with log_context(request_id=request_id):
            try:
                response = await call_next(request)
            except Exception:
                # Unexpected failure: log with the id, then let the global handler
                # build the safe 500 response.
                elapsed_ms = (time.perf_counter() - started) * 1000
                logger.exception(
                    "request_failed method=%s path=%s duration_ms=%.1f",
                    request.method, request.url.path, elapsed_ms,
                )
                raise

            elapsed_ms = (time.perf_counter() - started) * 1000
            response.headers[REQUEST_ID_HEADER] = request_id
            response.headers["X-Process-Time-ms"] = f"{elapsed_ms:.1f}"

            # Health probes are called every few seconds by a load balancer; logging
            # them all would drown the log. Log them at DEBUG instead.
            log = (
                logger.debug
                if request.url.path in ("/health", "/api/v1/health")
                else logger.info
            )
            # Request id, user id and project id are appended by the formatter from
            # the logging context - they are not repeated in this message.
            log(
                "request method=%s path=%s status=%s duration_ms=%.1f",
                request.method, request.url.path, response.status_code, elapsed_ms,
            )
            return response
