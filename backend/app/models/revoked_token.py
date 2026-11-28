"""Revoked JWT ids - the answer to "how do you log out with stateless tokens?".

THE PROBLEM
-----------
A JWT is valid until it expires, and the server keeps no session. That is why JWTs
scale so well - and why "logout" is not free: deleting the token in the browser does
not stop anyone who copied it.

THE SOLUTION USED HERE
----------------------
Record the token's `jti` (its unique id) when the user logs out, and reject any
request carrying a revoked jti. This is a *deny-list*, so it costs one indexed lookup
per authenticated request.

Trade-offs, stated honestly:

* Deny-list (this design): immediate revocation, one extra query per request,
  storage grows with the number of logouts. Expired rows are purged, so the table
  stays small (at most: logouts within one token lifetime).
* Allow-list (session table): every token tracked, instant revocation, but it
  reintroduces server-side session state - exactly what JWT was meant to avoid.
* No revocation (short-lived tokens only): cheapest, but "logout" is cosmetic and a
  stolen token stays valid until expiry.

This table is also the reason the JWT expiry is kept short (60 minutes by default):
the smaller the window, the less a deny-list has to remember.

KANNADA: JWT ಸರ್ವರ್‌ನಲ್ಲಿ ಉಳಿಯುವುದಿಲ್ಲ, ಆದ್ದರಿಂದ logout ಮಾಡಿದಾಗ ಆ ಟೋಕನ್
ಅನ್ನು "ರದ್ದು" ಎಂದು ದಾಖಲಿಸಬೇಕು. ಇಲ್ಲಿ jti (ಪ್ರತಿ ಟೋಕನ್‌ನ ವಿಶಿಷ್ಟ ಸಂಖ್ಯೆ)
ಇಟ್ಟುಕೊಳ್ಳುತ್ತೇವೆ. ಇದು deny-list - ಪ್ರತಿ request ಗೆ ಒಂದು ಸಣ್ಣ lookup ಹೆಚ್ಚು.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime


class RevokedToken(Base):
    """One row per logged-out access token, kept until that token would expire."""

    __tablename__ = "revoked_tokens"

    # jti is the natural primary key: globally unique, no surrogate id needed, and
    # the lookup is a primary-key hit on every authenticated request.
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)

    # The first foreign key in the schema. If a user row were ever removed, their
    # revocation rows go with it instead of becoming orphans.
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Kept so expired rows can be purged in one statement: past this moment the
    # token is rejected by its own `exp` claim anyway.
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<RevokedToken jti={self.jti[:8]}... user_id={self.user_id}>"
