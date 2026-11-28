"""Reusable error-response declarations for every router.

WHY THIS FILE EXISTS
--------------------
Two separate problems, one solution:

1. **Documentation honesty.** By default FastAPI documents a 422 as its own
   `HTTPValidationError` shape. We reshape 422 into our standard envelope, so the
   default documentation would be *wrong*. Declaring the real models here fixes
   that.

2. **Schema registration.** A model referenced only inside exception handlers
   never appears in `/openapi.json`, so the frontend cannot generate a type for
   it. Declaring it on the routers publishes it.

Pass `responses=ERROR_RESPONSES` to `APIRouter(...)` and every route in that
router documents the same error contract - which is also the contract the
frontend relies on.

KANNADA: ನಮ್ಮ ಎಲ್ಲಾ errors ಒಂದೇ ರೂಪ. ಆ ರೂಪವನ್ನು ಇಲ್ಲಿ ಒಮ್ಮೆ ಬರೆದರೆ, ಎಲ್ಲಾ
routers ಅದನ್ನೇ ಬಳಸುತ್ತವೆ, ಮತ್ತು /docs ನಲ್ಲಿ ಸರಿಯಾದ ಮಾಹಿತಿ ಕಾಣುತ್ತದೆ.
"""

from __future__ import annotations

from app.schemas.common import ErrorResponse

ERROR_RESPONSES: dict[int | str, dict] = {
    422: {
        "model": ErrorResponse,
        "description": "Request validation failed (wrong type, missing field, bad query value).",
    },
    500: {
        "model": ErrorResponse,
        "description": "Unexpected server error. Internal details are logged, never returned.",
    },
}

# Protected routers additionally document the two authentication failures, so a
# frontend developer reading /docs sees the whole contract on the endpoint itself.
PROTECTED_RESPONSES: dict[int | str, dict] = {
    401: {
        "model": ErrorResponse,
        "description": "Missing, expired, malformed or revoked access token.",
    },
    403: {
        "model": ErrorResponse,
        "description": "Authenticated, but this role may not perform the action.",
    },
    **ERROR_RESPONSES,
}
