"""Versioned system router - the first modular router of the application.

WHY A MODULE PER CONCEPT
------------------------
`main.py` must not know what a project, an evidence file or a risk is. Each
concept gets its own module here, and `router.py` assembles them. Phase 5 adds
`projects.py`, Phase 6 `evidence.py`, Phase 7 `verification.py` - and `main.py`
never changes.

This module is intentionally small: it proves the wiring works before the heavy
features arrive.

KANNADA: ಪ್ರತಿ ವಿಷಯಕ್ಕೆ (project, evidence, risk) ಒಂದು ಪ್ರತ್ಯೇಕ ಫೈಲ್. `main.py`
ಎಲ್ಲವನ್ನೂ ತಿಳಿಯಬೇಕಿಲ್ಲ - ಅದು ಕೇವಲ router ಸೇರಿಸುತ್ತದೆ. ಹೀಗೆ ಮಾಡಿದರೆ ಹೊಸ feature
ಸೇರಿಸುವಾಗ ಹಳೆಯ ಕೋಡ್ ಮುಟ್ಟಬೇಕಿಲ್ಲ.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Response, status

from app.api.responses import ERROR_RESPONSES
from app.core.config import settings
from app.schemas.common import ApiInfo, HealthReport
from app.services.health import build_health_report

router = APIRouter(tags=["system"], responses=ERROR_RESPONSES)


@router.get(
    "/info",
    response_model=ApiInfo,
    summary="API metadata",
    description="What this API version is and which endpoints it currently exposes.",
)
def api_info() -> ApiInfo:
    """Describe the API from the API itself, so docs cannot drift from reality."""
    return ApiInfo(
        name=settings.app_name,
        version=settings.app_version,
        api_prefix=settings.api_v1_prefix,
        docs_url="/docs",
        endpoints=[
            "GET /",
            "GET /health",
            f"GET {settings.api_v1_prefix}/info",
            f"GET {settings.api_v1_prefix}/health",
        ],
    )


@router.get(
    "/health",
    response_model=HealthReport,
    summary="API health (detailed)",
    description=(
        "Same facts as `/health`, but this version can be asked for a compact "
        "answer with `include_details=false`. Invalid values return a 422 "
        "validation error in the standard error envelope."
    ),
    responses={
        503: {"model": HealthReport, "description": "At least one check is degraded."}
    },
)
def api_health(
    response: Response,
    include_details: bool = Query(
        default=True,
        description="When false, the individual checks are omitted and only the verdict is returned.",
    ),
) -> HealthReport:
    """`include_details` is a real parameter, so it also demonstrates how FastAPI
    validates query strings: `?include_details=maybe` is a 422, not a crash."""
    report = build_health_report()

    if not include_details:
        report = report.model_copy(update={"checks": []})

    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return report
