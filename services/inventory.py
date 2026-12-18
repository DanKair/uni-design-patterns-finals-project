"""Inventory service: stock reservation / release. Publishes LowStock events."""
from typing import Sequence

from sqlalchemy.orm import Session

from core.events import LowStock, event_bus
from exceptions.domain import ValidationError
from repositories.products import ProductRepository

LOW_STOCK_THRESHOLD = 3


class InventoryService:
    def __init__(self, db: Session):
        self.db = db
        self.products = ProductRepository(db)

    def reserve(self, lines: Sequence[tuple[int, int, str]]) -> None:
        """
        Takes [(product_id, quantity, name), ...] and decrements stock atomically.
        If ANY line fails, raise -> the caller's transaction rolls back every decrement.
        """
        for product_id, quantity, name in lines:
            if not self.products.decrement_stock(product_id, quantity):
                raise ValidationError(f"Sorry, “{name}” no longer has enough stock.")

            product = self.products.get(product_id)
            self.db.refresh(product, ["stock_quantity"])
            if product.stock_quantity <= LOW_STOCK_THRESHOLD:
                event_bus.publish(LowStock(product_id=product.id, product_name=product.name,
                                           stock_left=product.stock_quantity), self.db)

    def release(self, lines: Sequence[tuple[int, int]]) -> None:
        """Returns stock (order cancelled). Deleted products (id None) are skipped."""
        for product_id, quantity in lines:
            if product_id is not None:
                self.products.increment_stock(product_id, quantity)
