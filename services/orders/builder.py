"""
PATTERN: Builder (Creational)

Problem: an Order has many parts — customer, items (price snapshots), address,
shipping method, payment method, promo code — and several DERIVED values
(subtotal, discount, shipping cost, total) that must be computed in the right
order and validated. A constructor with 10 arguments is unreadable and makes it
easy to forget a step (e.g. computing the total before applying the discount).

Solution: a fluent builder. Each method sets one part; `build()` validates
everything, runs the pricing strategies and returns a consistent Order.

    order = (OrderBuilder()
             .for_customer(user)
             .with_cart_items(cart)
             .ship_to(address, "express")
             .pay_with("kaspi")
             .apply_promo("STUDENT10")
             .build())
"""
from typing import Optional, Sequence

from exceptions.domain import ValidationError
from models.carts import CartItem
from models.order_items import OrderItem
from models.orders import Order, OrderStatus
from models.users import User
from services.payments.factory import PaymentGatewayFactory
from services.pricing import get_shipping_strategy, resolve_discount


class OrderBuilder:
    def __init__(self):
        self._user: Optional[User] = None
        self._items: list[OrderItem] = []
        self._address: str = ""
        self._shipping_method: str = "standard"
        self._payment_method: str = ""
        self._promo_code: Optional[str] = None
        self._comment: Optional[str] = None

    # ---- fluent setters (each returns self so calls can be chained) ----------
    def for_customer(self, user: User) -> "OrderBuilder":
        self._user = user
        return self

    def with_cart_items(self, cart_items: Sequence[CartItem]) -> "OrderBuilder":
        # Snapshot name + price NOW: later price changes must not alter this order
        self._items = [
            OrderItem(product_id=ci.product_id, product_name=ci.product.name,
                      price_at_purchase=ci.product.price, quantity=ci.quantity)
            for ci in cart_items
        ]
        return self

    def ship_to(self, address: str, method: str = "standard") -> "OrderBuilder":
        self._address = (address or "").strip()
        self._shipping_method = method
        return self

    def pay_with(self, method: str) -> "OrderBuilder":
        self._payment_method = method
        return self

    def apply_promo(self, code: Optional[str]) -> "OrderBuilder":
        self._promo_code = code
        return self

    def with_comment(self, comment: Optional[str]) -> "OrderBuilder":
        self._comment = (comment or "").strip()[:500] or None
        return self

    # ---- final step ----------------------------------------------------------
    def build(self) -> Order:
        """
        Algorithm FLOW:
        1. Validate required parts (customer, items, address, payment method).
        2. subtotal = Σ price × qty
        3. discount = DiscountStrategy.calculate(...)
        4. shipping = ShippingStrategy.cost(subtotal - discount)
        5. total    = subtotal - discount + shipping
        """
        if self._user is None:
            raise ValidationError("Order has no customer")
        if not self._items:
            raise ValidationError("Your cart is empty")
        if self._shipping_method != "pickup" and len(self._address) < 5:
            raise ValidationError("Please enter a delivery address")
        if self._payment_method not in PaymentGatewayFactory.available_methods():
            raise ValidationError("Please choose a payment method")

        item_count = sum(item.quantity for item in self._items)
        subtotal = sum(item.subtotal for item in self._items)

        discount_strategy, applied_code = resolve_discount(self._promo_code, item_count)
        discount = discount_strategy.calculate(subtotal, item_count)

        shipping_strategy = get_shipping_strategy(self._shipping_method)
        shipping_cost = shipping_strategy.cost(subtotal - discount)

        return Order(
            user_id=self._user.id,
            status=OrderStatus.PENDING.value,
            subtotal=subtotal,
            discount=discount,
            shipping_cost=shipping_cost,
            total=subtotal - discount + shipping_cost,
            promo_code=applied_code,
            shipping_method=self._shipping_method,
            payment_method=self._payment_method,
            shipping_address=self._address or "Pickup: ElectroMarket store, Almaty, Abay ave 52",
            comment=self._comment,
            items=self._items,
        )
