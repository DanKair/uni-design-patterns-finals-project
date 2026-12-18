"""
PATTERN: Factory Method (Creational)

Problem: checkout receives a string from the form ("kaspi", "card", "cash") and
needs a fully assembled gateway object (adapter + SDK + decorators). Building that
with if/elif inside checkout would mix object construction with business logic
and require editing checkout for every new provider.

Solution: one place that knows HOW to build each gateway. New provider = one
`register()` call; nobody else changes (Open/Closed Principle).
"""
from typing import Callable

from exceptions.domain import ValidationError
from services.payments.adapters import CardGatewayAdapter, CashOnDeliveryGateway, KaspiPayAdapter
from services.payments.base import PaymentGateway, PaymentMethod
from services.payments.decorators import LoggingPaymentGateway, RetryingPaymentGateway


class PaymentGatewayFactory:
    _builders: dict[str, Callable[[], PaymentGateway]] = {}

    @classmethod
    def register(cls, method: PaymentMethod, builder: Callable[[], PaymentGateway]) -> None:
        cls._builders[method.value] = builder

    @classmethod
    def create(cls, method: str) -> PaymentGateway:
        builder = cls._builders.get(method)
        if builder is None:
            raise ValidationError(f"Unsupported payment method: {method}")
        return builder()

    @classmethod
    def available_methods(cls) -> list[str]:
        return list(cls._builders)


# Online providers get retries + logging; cash has no network call, so no retry needed.
PaymentGatewayFactory.register(
    PaymentMethod.KASPI, lambda: LoggingPaymentGateway(RetryingPaymentGateway(KaspiPayAdapter())))
PaymentGatewayFactory.register(
    PaymentMethod.CARD, lambda: LoggingPaymentGateway(RetryingPaymentGateway(CardGatewayAdapter())))
PaymentGatewayFactory.register(PaymentMethod.CASH, lambda: CashOnDeliveryGateway())
