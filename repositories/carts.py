from typing import Optional, Sequence

from sqlalchemy import delete, func, select

from models.carts import CartItem
from repositories.base import BaseRepository


class CartRepository(BaseRepository[CartItem]):
    model = CartItem

    def items_for(self, user_id: int) -> Sequence[CartItem]:
        return self.db.execute(
            select(CartItem).where(CartItem.user_id == user_id).order_by(CartItem.product_id)
        ).scalars().all()

    def get_item(self, user_id: int, product_id: int) -> Optional[CartItem]:
        return self.db.get(CartItem, (user_id, product_id))

    def count_items(self, user_id: int) -> int:
        return self.db.execute(
            select(func.coalesce(func.sum(CartItem.quantity), 0)).where(CartItem.user_id == user_id)
        ).scalar_one()

    def clear(self, user_id: int) -> None:
        self.db.execute(delete(CartItem).where(CartItem.user_id == user_id))
