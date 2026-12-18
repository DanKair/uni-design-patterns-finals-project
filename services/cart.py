from dataclasses import dataclass
from typing import Sequence

from sqlalchemy.orm import Session

from exceptions.domain import NotFoundError, ValidationError
from models.carts import CartItem
from repositories.carts import CartRepository
from repositories.products import ProductRepository

MAX_QTY_PER_ITEM = 10


@dataclass
class CartView:
    """Read model for templates and API responses."""
    items: Sequence[CartItem]

    @property
    def total(self) -> int:
        return sum(item.subtotal for item in self.items)

    @property
    def item_count(self) -> int:
        return sum(item.quantity for item in self.items)


class CartService:
    def __init__(self, db: Session):
        self.db = db
        self.carts = CartRepository(db)
        self.products = ProductRepository(db)

    def get_cart(self, user_id: int) -> CartView:
        return CartView(self.carts.items_for(user_id))

    def count(self, user_id: int) -> int:
        return self.carts.count_items(user_id)

    def add(self, user_id: int, product_id: int, quantity: int = 1) -> None:
        """
        Algorithm FLOW:
        1. Product must exist.
        2. New quantity = what's already in the cart + requested.
        3. Validate against stock and per-item limit.
        4. Insert or update the cart row.
        """
        product = self.products.get(product_id)
        if product is None:
            raise NotFoundError("Product not found")
        if quantity < 1:
            raise ValidationError("Quantity must be at least 1")

        item = self.carts.get_item(user_id, product_id)
        new_quantity = (item.quantity if item else 0) + quantity
        self._check_limits(product.stock_quantity, new_quantity)

        if item:
            item.quantity = new_quantity
        else:
            self.carts.add(CartItem(user_id=user_id, product_id=product_id, quantity=new_quantity))
        self.db.commit()

    def set_quantity(self, user_id: int, product_id: int, quantity: int) -> None:
        item = self.carts.get_item(user_id, product_id)
        if item is None:
            raise NotFoundError("Item is not in your cart")
        if quantity <= 0:
            return self.remove(user_id, product_id)
        self._check_limits(item.product.stock_quantity, quantity)
        item.quantity = quantity
        self.db.commit()

    def remove(self, user_id: int, product_id: int) -> None:
        item = self.carts.get_item(user_id, product_id)
        if item:
            self.carts.delete(item)
            self.db.commit()

    @staticmethod
    def _check_limits(stock: int, quantity: int) -> None:
        if quantity > MAX_QTY_PER_ITEM:
            raise ValidationError(f"You can buy at most {MAX_QTY_PER_ITEM} of one item")
        if quantity > stock:
            raise ValidationError(f"Only {stock} left in stock")
