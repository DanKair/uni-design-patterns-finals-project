import logging
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.users import User, UserRole
from repositories.misc import NotificationRepository
from services.notifications.channels import NotificationChannelFactory

logger = logging.getLogger("electromarket.notifications")


class NotificationService:
    def __init__(self, db: Session):
        self.db = db
        self.notifications = NotificationRepository(db)

    def notify(self, user: User, title: str, body: str,
               channels: Iterable[str] = ("in_app", "email")) -> None:
        """Sends through each channel. One failing channel never blocks the others."""
        for name in channels:
            try:
                NotificationChannelFactory.create(name, self.db).send(user, title, body)
            except Exception as error:
                logger.warning("channel %s failed for user %s: %s", name, user.id, error)

    def notify_staff(self, title: str, body: str) -> None:
        staff = self.db.execute(
            select(User).where(User.role.in_([UserRole.MANAGER.value, UserRole.ADMIN.value]))
        ).scalars().all()
        for user in staff:
            self.notify(user, title, body, channels=("in_app",))

    # ---- reading (bell icon) ----------------------------------------------
    def list_for(self, user_id: int):
        return self.notifications.for_user(user_id)

    def unread_count(self, user_id: int) -> int:
        return self.notifications.unread_count(user_id)

    def mark_all_read(self, user_id: int) -> None:
        self.notifications.mark_all_read(user_id)
        self.db.commit()
