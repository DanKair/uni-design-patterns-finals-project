from typing import Optional

from sqlalchemy import select, update

from models.users import User
from repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    def get_by_email(self, email: str) -> Optional[User]:
        return self.db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    def bump_token_version(self, user_id: int) -> None:
        self.db.execute(
            update(User).where(User.id == user_id).values(token_version=User.token_version + 1)
        )
