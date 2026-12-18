from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from core.clock import utcnow
from core.database import Base


class RefreshToken(Base):
    """
    Server-side record of every refresh token we issued.

    The refresh token itself is an OPAQUE random string (not a JWT). We store only
    its SHA-256 hash, so a leaked database cannot be used to log in as anybody.
    """
    __tablename__ = "refresh_tokens"

    # JWT ID - unique identifier of the session. The access token's "sid" claim points here.
    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)

    # All tokens created by rotating the same login share one family_id.
    # If a revoked token of the family is reused -> the whole family is revoked (theft detection).
    family_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)

    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    replaced_by: Mapped[Optional[str]] = mapped_column(String(36))

    # Device info shown on the "Active sessions" page
    ip_address: Mapped[Optional[str]] = mapped_column(String(45))
    user_agent: Mapped[Optional[str]] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and self.expires_at > utcnow()
