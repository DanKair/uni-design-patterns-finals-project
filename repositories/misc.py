"""Small repositories for notifications and the audit log."""
from typing import Sequence

from sqlalchemy import func, select, update

from models.audit_logs import AuditLog
from models.notifications import Notification
from repositories.base import BaseRepository


class NotificationRepository(BaseRepository[Notification]):
    model = Notification

    def for_user(self, user_id: int, limit: int = 50) -> Sequence[Notification]:
        return self.db.execute(
            select(Notification).where(Notification.user_id == user_id)
            .order_by(Notification.id.desc()).limit(limit)
        ).scalars().all()

    def unread_count(self, user_id: int) -> int:
        return self.db.execute(
            select(func.count()).select_from(Notification)
            .where(Notification.user_id == user_id, Notification.is_read.is_(False),
                   Notification.channel == "in_app")
        ).scalar_one()

    def mark_all_read(self, user_id: int) -> None:
        self.db.execute(
            update(Notification).where(Notification.user_id == user_id).values(is_read=True)
        )


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog

    def latest(self, limit: int = 100) -> Sequence[AuditLog]:
        return self.db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).scalars().all()

