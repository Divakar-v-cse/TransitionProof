"""Custom column types shared by every model.

WHY A UTC DATETIME TYPE
-----------------------
`DateTime(timezone=True)` is honest on PostgreSQL (TIMESTAMPTZ) but SQLite has no
timezone support: it stores the wall-clock digits and returns a **naive** datetime.
The API then serialises `2026-11-28T06:41:02` with no offset, and a browser in India
reads it as local time - five and a half hours of silent error in every report.

This TypeDecorator fixes it at the boundary:

  * on write: refuse naive values, normalise everything to UTC;
  * on read:  re-attach UTC to naive values coming back from SQLite.

The result is identical behaviour on SQLite and PostgreSQL, and timestamps that
serialise as `...Z` everywhere.

KANNADA: SQLite ಗೆ timezone ಇಲ್ಲ - ಓದುವಾಗ timezone ಮರೆತುಹೋಗುತ್ತದೆ. ಆದ್ದರಿಂದ
ಬರೆಯುವಾಗ UTC ಗೆ ಬದಲಿಸಿ, ಓದುವಾಗ UTC ಎಂದು ಮತ್ತೆ ಸೇರಿಸುತ್ತೇವೆ. ಹೀಗೆ ಎರಡೂ
database ನಲ್ಲಿ ಒಂದೇ ರೀತಿ ವರ್ತಿಸುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware datetime that round-trips correctly through SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            # Fail loudly: a naive datetime here means a bug upstream, and silently
            # assuming UTC is how wrong timestamps reach production reports.
            raise ValueError("UTCDateTime requires a timezone-aware datetime")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
