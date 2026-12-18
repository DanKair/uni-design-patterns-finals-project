from typing import Optional, Sequence

from sqlalchemy import delete, select, update

from core.clock import utcnow
from models.tokens import RefreshToken
from repositories.base import BaseRepository


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    model = RefreshToken

    def get_by_hash(self, token_hash: str) -> Optional[RefreshToken]:
        return self.db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        ).scalar_one_or_none()

    def revoke(self, jti: str, replaced_by: Optional[str] = None) -> bool:
        """
        Conditional UPDATE: only revokes a token that is still active.
        Returns False if it was already revoked -> two parallel refreshes can't both win.
        """
        result = self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.jti == jti, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow(), replaced_by=replaced_by)
        )
        return result.rowcount == 1

    def revoke_family(self, family_id: str) -> None:
        self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )

    def revoke_all_for_user(self, user_id: int) -> int:
        result = self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        return result.rowcount

    def active_for_user(self, user_id: int) -> Sequence[RefreshToken]:
        return self.db.execute(
            select(RefreshToken)
            .where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > utcnow(),
            )
            .order_by(RefreshToken.created_at.desc())
        ).scalars().all()

    def purge_expired(self) -> None:
        """Expired rows are useless (the token is rejected anyway) -> keep the table small."""
        self.db.execute(delete(RefreshToken).where(RefreshToken.expires_at < utcnow()))
