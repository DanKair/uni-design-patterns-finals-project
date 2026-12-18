"""
PATTERN: Observer (a.k.a. Publish/Subscribe, Event Bus)

Problem it solves
-----------------
When an order is cancelled we must: return stock, refund the payment, notify the
customer and write an audit record. If the order service called all of those
directly, it would depend on 4 other services and every new reaction ("also send
to analytics") would mean editing the order service.

Solution
--------
The order service only PUBLISHES `OrderCancelled`. Inventory, payments,
notifications and audit SUBSCRIBE to it. Publisher and subscribers don't know
each other (loose coupling, Open/Closed Principle).

Microservice note
-----------------
Here the bus is in-process and synchronous (simple, transactional, testable).
To split the app into microservices you would replace `EventBus.publish()` with a
message broker (Redis Streams, RabbitMQ, Kafka) — the handlers stay the same.
"""
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from sqlalchemy.orm import Session

from core.clock import utcnow

logger = logging.getLogger("electromarket.events")


# ---------------------------------------------------------------- event types
@dataclass(frozen=True)
class DomainEvent:
    occurred_at: datetime = field(default_factory=utcnow, kw_only=True)


@dataclass(frozen=True)
class OrderPlaced(DomainEvent):
    order_id: int
    user_id: int
    total: int


@dataclass(frozen=True)
class OrderStatusChanged(DomainEvent):
    order_id: int
    user_id: int
    from_status: str
    to_status: str
    actor_id: Optional[int] = None


@dataclass(frozen=True)
class OrderCancelled(DomainEvent):
    order_id: int
    user_id: int
    previous_status: str


@dataclass(frozen=True)
class PaymentFailed(DomainEvent):
    user_id: int
    amount: int
    provider: str
    reason: str


@dataclass(frozen=True)
class LowStock(DomainEvent):
    product_id: int
    product_name: str
    stock_left: int


Handler = Callable[[DomainEvent, Session], None]


@dataclass
class _Subscription:
    handler: Handler
    critical: bool


# ---------------------------------------------------------------- the bus
class EventBus:
    def __init__(self):
        self._subscribers: dict[type, list[_Subscription]] = defaultdict(list)

    def subscribe(self, event_type: type, handler: Handler, *, critical: bool = False) -> None:
        """
        critical=True  -> a failure in this handler aborts the whole operation
                          (e.g. stock MUST be returned when an order is cancelled).
        critical=False -> failures are logged and ignored
                          (a broken e-mail server must not block checkout).
        """
        self._subscribers[event_type].append(_Subscription(handler, critical))

    def publish(self, event: DomainEvent, db: Session) -> None:
        """Calls every subscriber of this event type, in subscription order."""
        for sub in self._subscribers[type(event)]:
            try:
                sub.handler(event, db)
            except Exception:
                if sub.critical:
                    raise
                logger.exception("Non-critical handler %s failed for %s",
                                 getattr(sub.handler, "__qualname__", sub.handler), type(event).__name__)

    def clear(self) -> None:
        self._subscribers.clear()


# Singleton instance shared by the whole application (subscriptions are wired in main.py)
event_bus = EventBus()
