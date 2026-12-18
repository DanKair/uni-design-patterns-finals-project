"""
The payment abstraction the rest of the app depends on.

Dependency Inversion Principle: the checkout code depends on THIS interface,
never on Kaspi's or a card processor's SDK directly.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class PaymentMethod(str, Enum):
    KASPI = "kaspi"      # Kaspi Pay invoice (phone-based)
    CARD = "card"        # bank card via an international processor
    CASH = "cash"        # cash / card to the courier on delivery


@dataclass
class PaymentResult:
    success: bool
    status: str                         # PaymentStatus value
    transaction_id: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 1


class TransientPaymentError(Exception):
    """Temporary failure (timeout, 503). Safe to retry."""


class PaymentGateway(ABC):
    """Every payment provider must offer exactly these two operations."""
    name: str

    @abstractmethod
    def charge(self, *, amount: int, order_reference: str, customer_phone: Optional[str]) -> PaymentResult:
        """Charge `amount` tenge. Must not raise for business declines — return success=False."""

    @abstractmethod
    def refund(self, *, transaction_id: str, amount: int) -> PaymentResult:
        """Return money for a previous successful charge."""
