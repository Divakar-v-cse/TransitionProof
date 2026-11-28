"""One time helper, so every timestamp in the project means the same thing.

WHY NOT `datetime.utcnow()`
---------------------------
`datetime.utcnow()` returns a *naive* datetime: it has no timezone, so nothing
downstream can tell whether it is UTC or local. FastAPI then serialises it without
an offset, and a browser in India silently interprets it as local time - a bug that
only shows up in reports.

`datetime.now(UTC)` is timezone-aware and serialises as `...Z`, which every client
parses correctly.

KANNADA: ಸಮಯವನ್ನು ಯಾವಾಗಲೂ UTC (timezone ಸಹಿತ) ಆಗಿ ದಾಖಲಿಸುತ್ತೇವೆ. ಹೀಗೆ ಮಾಡದಿದ್ದರೆ
ಬೇರೆ ದೇಶದ ಬ್ರೌಸರ್ ತಪ್ಪಾಗಿ ಅರ್ಥ ಮಾಡಿಕೊಳ್ಳುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(UTC)
