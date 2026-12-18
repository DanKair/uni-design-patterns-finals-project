from typing import Optional

from sqlalchemy.orm import Session

from models.audit_logs import AuditLog
from repositories.misc import AuditLogRepository


class AuditService:
    """Writes to the append-only audit journal (security + business events)."""

    def __init__(self, db: Session):
        self.db = db
        self.logs = AuditLogRepository(db)

    def log(self, event: str, *, user_id: Optional[int] = None, ip: Optional[str] = None,
            commit: bool = True, **details) -> None:
        self.logs.add(AuditLog(event=event, user_id=user_id, ip_address=ip, details=details))
        if commit:
            self.db.commit()

    def latest(self, limit: int = 100):
        return self.logs.latest(limit)
