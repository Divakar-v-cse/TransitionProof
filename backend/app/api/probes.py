"""Unversioned service probes: GET / and GET /health.

WHY THESE TWO ROUTES ARE NOT UNDER /api/v1
-----------------------------------------
They are consumed by *infrastructure*, not by the frontend:

  * an AWS ALB target group health check calls a fixed path every few seconds;
  * a container orchestrator liveness probe does the same;
  * a monitoring system scrapes it.

Infrastructure configuration must not break when you release API v2. So the probes
stay at a stable, unversioned path, while business endpoints live under
`/api/v1/...`. In Phase 15 Terraform will point the ALB health check at
`/health`, and nothing has to change.

KANNADA: `/health` ಅನ್ನು load balancer (AWS ALB) ಪ್ರತಿ ಕೆಲವು ಸೆಕೆಂಡಿಗೆ
ಕರೆಯುತ್ತದೆ. ಆದ್ದರಿಂದ ಅದು version ಇಲ್ಲದ ಸ್ಥಿರ ಹಾದಿಯಲ್ಲಿ ಇರಬೇಕು. Frontend
ಬಳಸುವ business APIs ಮಾತ್ರ `/api/v1/` ಒಳಗೆ.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Response, status

from app.api.responses import ERROR_RESPONSES
from app.core.config import settings
from app.schemas.common import HealthReport, ServiceInfo
from app.services.health import build_health_report

router = APIRouter(tags=["service"], responses=ERROR_RESPONSES)


@router.get(
    "/",
    response_model=ServiceInfo,
    summary="Service identity card",
    description="Minimal information about the running service. Useful for smoke tests.",
)
def service_card() -> ServiceInfo:
    """Answer "what is this process, and which version is it running?".

    Every deploy changes the version, so this endpoint is also the cheapest way
    to confirm that a deployment actually replaced the old instance.
    """
    return ServiceInfo(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        api_prefix=settings.api_v1_prefix,
        docs_url="/docs",
        health_url="/health",
        timestamp=datetime.now(UTC),
    )


@router.get(
    "/health",
    response_model=HealthReport,
    summary="Health probe (liveness + readiness)",
    description=(
        "Returns 200 when every check is ok, and **503** when any check is "
        "degraded, so a load balancer removes the instance automatically. "
        "A check in state `not_configured` is reported but does not fail the probe."
    ),
    responses={
        503: {"model": HealthReport, "description": "At least one check is degraded."}
    },
)
def health(response: Response) -> HealthReport:
    """Report the facts, then let the status code express the verdict.

    Beginners often return 200 with `{"status": "down"}`. That is wrong for
    infrastructure: a load balancer reads the status code, not the JSON body.
    """
    report = build_health_report()

    if report.status != "ok":
        # Setting the attribute is how a sync endpoint overrides the status code
        # while still returning the declared response_model.
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return report
