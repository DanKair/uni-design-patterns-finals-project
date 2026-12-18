"""Unit tests for each design pattern in isolation (no HTTP)."""
from types import SimpleNamespace

import pytest
from starlette.responses import Response

from core.events import EventBus, LowStock
from core.middleware import SecurityCheck
from exceptions.domain import InvalidTransitionError, ValidationError
from models.payments import PaymentStatus
from services.orders.builder import OrderBuilder
from services.payments.adapters import KaspiPayAdapter
from services.payments.base import PaymentGateway, PaymentResult, TransientPaymentError
from services.payments.decorators import RetryingPaymentGateway
from services.payments.factory import PaymentGatewayFactory
from services.pricing import (BulkDiscount, ExpressShipping, FixedAmountDiscount, PercentageDiscount,
                              StandardShipping, resolve_discount)
from services.orders.states import STATES


# ---------------------------------------------------------------- Strategy
def test_discount_strategies_are_interchangeable():
    assert PercentageDiscount(10, max_discount=5_000).calculate(100_000, 1) == 5_000
    assert FixedAmountDiscount(5_000, min_subtotal=50_000).calculate(60_000, 1) == 5_000
    assert BulkDiscount(min_items=3, percent=3).calculate(100_000, 3) == 3_000
    assert BulkDiscount(min_items=3, percent=3).calculate(100_000, 2) == 0
    with pytest.raises(ValidationError):
        FixedAmountDiscount(5_000, min_subtotal=50_000).calculate(10_000, 1)


def test_shipping_strategies():
    assert StandardShipping().cost(9_999) == 1_500 and StandardShipping().cost(10_000) == 0
    assert ExpressShipping().cost(1_000_000) == 3_000


def test_bulk_discount_applies_automatically_without_promo():
    strategy, code = resolve_discount(None, item_count=3)
    assert isinstance(strategy, BulkDiscount) and code is None


# ---------------------------------------------------------------- Builder
def _cart_item(price, qty, pid=1):
    return SimpleNamespace(product_id=pid, quantity=qty, product=SimpleNamespace(name=f"P{pid}", price=price))


def test_builder_computes_consistent_totals():
    order = (OrderBuilder().for_customer(SimpleNamespace(id=1))
             .with_cart_items([_cart_item(50_000, 2), _cart_item(5_000, 1, pid=2)])
             .ship_to("Almaty, Abay 1", "standard").pay_with("kaspi").apply_promo("WELCOME5000").build())
    assert order.subtotal == 105_000 and order.discount == 5_000
    assert order.shipping_cost == 0 and order.total == 100_000
    assert order.items[0].price_at_purchase == 50_000  # snapshot


def test_builder_validates_required_parts():
    with pytest.raises(ValidationError):
        OrderBuilder().for_customer(SimpleNamespace(id=1)).pay_with("kaspi").build()  # empty cart


# ---------------------------------------------------------------- State
def test_state_allows_only_legal_transitions():
    assert STATES["pending"].actions == ("pay", "cancel")
    assert STATES["shipped"].actions == ("deliver",)
    assert STATES["delivered"].actions == ()
    with pytest.raises(InvalidTransitionError):
        STATES["delivered"].cancel(machine=None)


# ---------------------------------------------------------------- Adapter / Decorator / Factory
def test_kaspi_adapter_converts_tenge_to_tiyn():
    calls = {}

    class FakeSDK:
        def create_invoice(self, phone, amount_tiyn, external_id):
            calls["amount"] = amount_tiyn
            return {"invoice_id": "KSP-1", "state": "PROCESSED"}

    result = KaspiPayAdapter(FakeSDK()).charge(amount=1_500, order_reference="x", customer_phone=None)
    assert calls["amount"] == 150_000 and result.success


class FlakyGateway(PaymentGateway):
    name = "flaky"

    def __init__(self, failures):
        self.failures = failures

    def charge(self, **_):
        if self.failures:
            self.failures -= 1
            raise TransientPaymentError("timeout")
        return PaymentResult(True, PaymentStatus.SUCCEEDED.value, "tx")

    def refund(self, **_):
        return PaymentResult(True, PaymentStatus.REFUNDED.value)


def test_retry_decorator_recovers_and_gives_up():
    ok = RetryingPaymentGateway(FlakyGateway(2), max_attempts=3, base_delay=0).charge(
        amount=1, order_reference="r", customer_phone=None)
    assert ok.success and ok.attempts == 3
    fail = RetryingPaymentGateway(FlakyGateway(5), max_attempts=3, base_delay=0).charge(
        amount=1, order_reference="r", customer_phone=None)
    assert not fail.success and fail.attempts == 3


def test_factory_builds_gateways_and_rejects_unknown():
    assert PaymentGatewayFactory.create("cash").name == "cash"
    assert PaymentGatewayFactory.create("kaspi").name == "kaspi"
    with pytest.raises(ValidationError):
        PaymentGatewayFactory.create("bitcoin")


# ---------------------------------------------------------------- Observer
def test_event_bus_critical_vs_best_effort_handlers():
    bus, seen = EventBus(), []
    bus.subscribe(LowStock, lambda e, db: (_ for _ in ()).throw(RuntimeError("smtp down")))  # best effort
    bus.subscribe(LowStock, lambda e, db: seen.append(e.product_id))
    bus.publish(LowStock(product_id=7, product_name="X", stock_left=1), db=None)
    assert seen == [7]   # the failing non-critical handler didn't stop the next one

    bus.subscribe(LowStock, lambda e, db: (_ for _ in ()).throw(RuntimeError("db down")), critical=True)
    with pytest.raises(RuntimeError):
        bus.publish(LowStock(product_id=7, product_name="X", stock_left=1), db=None)


# ---------------------------------------------------------------- Chain of Responsibility
def test_security_chain_stops_at_first_failing_handler():
    order = []

    class Pass(SecurityCheck):
        def check(self, request):
            order.append("pass")

    class Block(SecurityCheck):
        def check(self, request):
            order.append("block")
            return Response(status_code=403)

    class Never(SecurityCheck):
        def check(self, request):
            order.append("never")

    chain = Pass()
    chain.set_next(Block()).set_next(Never())
    assert chain.handle(request=None).status_code == 403
    assert order == ["pass", "block"]
