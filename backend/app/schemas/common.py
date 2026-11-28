"""Shared API schemas: the shape of what goes out over HTTP.

WHY THIS FILE EXISTS
--------------------
A Pydantic schema is a *contract*. It says: "this endpoint always returns these
fields, with these types". FastAPI uses it for three things at once:

  1. serialisation - Python objects become JSON;
  2. validation     - the response is checked before it leaves the server;
  3. documentation  - /docs is generated from these classes.

If the shape of the response is only "whatever the function happened to return",
the frontend has to guess, and a typo in a field name breaks the UI silently.

KANNADA: ಇದು API ಯ "ಒಪ್ಪಂದ" (contract). ಪ್ರತಿ endpoint ಯಾವ fields ಕೊಡುತ್ತದೆ
ಎಂದು ಇಲ್ಲಿ ಬರೆಯುತ್ತೇವೆ. ಹೀಗೆ ಬರೆದರೆ frontend ಗೆ ಗೊತ್ತಿರುತ್ತದೆ, ಮತ್ತು /docs
page ತಾನಾಗಿಯೇ ಈ ಮಾಹಿತಿಯಿಂದ ತಯಾರಾಗುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

HealthState = Literal["ok", "degraded"]
CheckState = Literal["ok", "degraded", "not_configured"]


class ServiceInfo(BaseModel):
    """Response for GET / - a short identity card for the running service."""

    service: str = Field(examples=["TransitionProof"])
    version: str = Field(examples=["0.1.0"])
    environment: str = Field(examples=["development"])
    status: Literal["ok"] = "ok"
    api_prefix: str = Field(examples=["/api/v1"])
    docs_url: str = Field(examples=["/docs"])
    health_url: str = Field(examples=["/health"])
    timestamp: datetime


class HealthCheckItem(BaseModel):
    """One named fact that contributed to the health verdict."""

    name: str = Field(examples=["storage"])
    status: CheckState
    detail: str = Field(examples=["storage directory is writable"])


class HealthReport(BaseModel):
    """Response for GET /health and GET /api/v1/health."""

    status: HealthState
    service: str
    version: str
    environment: str
    uptime_seconds: float = Field(ge=0, examples=[12.4])
    checks: list[HealthCheckItem]
    timestamp: datetime


class ApiInfo(BaseModel):
    """Response for GET /api/v1/info - what this API version offers."""

    name: str
    version: str
    api_prefix: str
    docs_url: str
    endpoints: list[str] = Field(
        default_factory=list,
        examples=[["GET /api/v1/health", "GET /api/v1/info"]],
    )


class ErrorBody(BaseModel):
    """Machine-readable error. `code` is stable; `message` is human text."""

    code: str = Field(examples=["not_found"])
    message: str = Field(examples=["No route matches GET /nope"])
    details: Any | None = None
    request_id: str | None = None
    timestamp: datetime


class ErrorResponse(BaseModel):
    """Every error the API returns has exactly this envelope.

    One consistent shape means the frontend writes ONE error handler instead of
    one per endpoint. `details` is where field-level validation errors go.
    """

    error: ErrorBody
