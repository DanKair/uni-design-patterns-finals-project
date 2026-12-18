"""
PATTERN: Strategy (Behavioral)

Problem: the shop has many ways to compute a discount (promo %, fixed amount,
bulk purchase...) and several delivery options (standard, express, pickup).
A big if/elif chain in checkout would grow forever and be impossible to test
one rule at a time.

Solution: each rule is a small class with the SAME method signature.
The checkout just asks "strategy, how much?" and doesn't care which one it got.
New promotion = new class (Open/Closed Principle).
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

from exceptions.domain import ValidationError


# ======================================================================= discounts
class DiscountStrategy(ABC):
    label: str = ""

    @abstractmethod
    def calculate(self, subtotal: int, item_count: int) -> int:
        """Returns the discount in tenge (never more than the subtotal)."""


class NoDiscount(DiscountStrategy):
    label = "No discount"

    def calculate(self, subtotal: int, item_count: int) -> int:
        return 0


@dataclass
class PercentageDiscount(DiscountStrategy):
    percent: int
    max_discount: int = 10**9
    label: str = ""

    def calculate(self, subtotal: int, item_count: int) -> int:
        return min(subtotal * self.percent // 100, self.max_discount)


@dataclass
class FixedAmountDiscount(DiscountStrategy):
    amount: int
    min_subtotal: int = 0
    label: str = ""

    def calculate(self, subtotal: int, item_count: int) -> int:
        if subtotal < self.min_subtotal:
            raise ValidationError(f"This promo code needs an order of at least {self.min_subtotal:,} ₸".replace(",", " "))
        return min(self.amount, subtotal)


@dataclass
class BulkDiscount(DiscountStrategy):
    """Automatic: N or more items in the cart -> X% off."""
    min_items: int = 3
    percent: int = 3
    label: str = "Bulk discount"

    def calculate(self, subtotal: int, item_count: int) -> int:
        return subtotal * self.percent // 100 if item_count >= self.min_items else 0


# Promo codes registry. In a bigger system this would be a DB table managed by marketing.
PROMO_CODES: dict[str, DiscountStrategy] = {
    "STUDENT10": PercentageDiscount(10, max_discount=50_000, label="Student −10% (max 50 000 ₸)"),
    "WELCOME5000": FixedAmountDiscount(5_000, min_subtotal=50_000, label="Welcome −5 000 ₸"),
    "IITU2026": PercentageDiscount(15, max_discount=100_000, label="IITU −15% (max 100 000 ₸)"),
}


def resolve_discount(promo_code: str | None, item_count: int) -> tuple[DiscountStrategy, str | None]:
    """
    Picks the discount strategy for this order:
    promo code if given (and valid) -> otherwise bulk discount -> otherwise none.
    """
    code = (promo_code or "").strip().upper()
    if code:
        if code not in PROMO_CODES:
            raise ValidationError("Unknown promo code")
        return PROMO_CODES[code], code
    bulk = BulkDiscount()
    if item_count >= bulk.min_items:
        return bulk, None
    return NoDiscount(), None


# ======================================================================= shipping
class ShippingMethod(str, Enum):
    STANDARD = "standard"
    EXPRESS = "express"
    PICKUP = "pickup"


class ShippingStrategy(ABC):
    label: str
    eta: str

    @abstractmethod
    def cost(self, subtotal: int) -> int:
        ...


class StandardShipping(ShippingStrategy):
    label, eta = "Standard delivery", "2–3 days"
    FREE_FROM = 10_000

    def cost(self, subtotal: int) -> int:
        return 0 if subtotal >= self.FREE_FROM else 1_500


class ExpressShipping(ShippingStrategy):
    label, eta = "Express delivery", "today, within 4 hours"

    def cost(self, subtotal: int) -> int:
        return 3_000


class PickupShipping(ShippingStrategy):
    label, eta = "Pickup from store", "tomorrow"

    def cost(self, subtotal: int) -> int:
        return 0


SHIPPING_STRATEGIES: dict[str, ShippingStrategy] = {
    ShippingMethod.STANDARD.value: StandardShipping(),
    ShippingMethod.EXPRESS.value: ExpressShipping(),
    ShippingMethod.PICKUP.value: PickupShipping(),
}


def get_shipping_strategy(method: str) -> ShippingStrategy:
    try:
        return SHIPPING_STRATEGIES[method]
    except KeyError:
        raise ValidationError("Unknown shipping method")
