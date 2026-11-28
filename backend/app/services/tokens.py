"""Token revocation: the deny-list behind logout.

A JWT cannot be "deleted" server-side, so logout records its `jti` here and every
authenticated request checks this table. That is one primary-key lookup per request -
cheap, and the only way to make logout mean something with stateless tokens.

KANNADA: ಟೋಕನ್ ಅನ್ನು ಅಳಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ, ಆದ್ದರಿಂದ "ಈ ಟೋಕನ್ ರದ್ದು" ಎಂದು ಇಲ್ಲಿ
ದಾಖಲಿಸುತ್ತೇವೆ. ಪ್ರತಿ request ಗೆ ಒಂದು ಸಣ್ಣ lookup - ಇದೇ logout ಗೆ ಅರ್ಥ ಕೊಡುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.time import utcnow
from app.models.revoked_token import RevokedToken

logger = get_logger(__name__)


def is_revoked(db: Session, jti: str) -> bool:
    """True when this token id was logged out (or revoked by an admin action)."""
    return db.get(RevokedToken, jti) is not None


def revoke_token(db: Session, *, jti: str, user_id: int, expires_at: datetime) -> None:
    """Record a revocation. Idempotent: logging out twice is not an error."""
    if db.get(RevokedToken, jti) is not None:
        return

    db.add(RevokedToken(jti=jti, user_id=user_id, expires_at=expires_at))
    try:
        db.commit()
    except IntegrityError:
        # Two simultaneous logout requests: the second loses the race, which is
        # exactly the desired end state.
        db.rollback()
        return

    # Only rows for tokens that are already expired are removed. Bounded growth:
    # the table can never hold more than "logouts within one token lifetime".
    purge_expired(db)
    logger.info("token_revoked user_id=%s jti=%s", user_id, jti[:8])


def purge_expired(db: Session, *, now: datetime | None = None) -> int:
    """Delete revocations whose token has expired and is therefore dead anyway."""
    moment = now or utcnow()
    result = db.execute(delete(RevokedToken).where(RevokedToken.expires_at < moment))
    db.commit()
    return int(result.rowcount or 0)


def count_revocations(db: Session) -> int:
    """Diagnostics helper: how many live revocations exist right now."""
    return int(db.scalar(select(RevokedToken.jti).count()) or 0)
