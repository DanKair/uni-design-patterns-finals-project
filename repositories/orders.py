from typing import Optional, Sequence

from sqlalchemy import select

from models.orders import Order
from repositories.base import BaseRepository


class OrderRepository(BaseRepository[Order]):
    model = Order

    def for_user(self, user_id: int) -> Sequence[Order]:
        return self.db.execute(
            select(Order).where(Order.user_id == user_id).order_by(Order.id.desc())
        ).scalars().all()

    def get_for_user(self, order_id: int, user_id: int) -> Optional[Order]:
        """Filtering by owner prevents IDOR: user A cannot open /orders/<id of user B>."""
        return self.db.execute(
            select(Order).where(Order.id == order_id, Order.user_id == user_id)
        ).scalar_one_or_none()

    def all_orders(self, status: str = "", limit: int = 200) -> Sequence[Order]:
        stmt = select(Order).order_by(Order.id.desc()).limit(limit)
        if status:
            stmt = stmt.where(Order.status == status)
        return self.db.execute(stmt).scalars().all()
