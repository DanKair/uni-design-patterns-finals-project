"""
Courier simulation: SHIPPED --(after N seconds)--> DELIVERED.

A background asyncio task wakes up every few seconds and delivers every order that has been
SHIPPED for at least `AUTO_DELIVER_AFTER_SECONDS`. The "shipped at" time comes from the order's
status history, so the timer survives server restarts (nothing is kept in memory).

The transition itself still goes through the State machine (`apply("deliver")`), so history,
events and notifications behave exactly like a manual delivery by staff (actor = None = system).
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from core.config import settings
from core.database import SessionLocal
from models.orders import Order, OrderStatus, OrderStatusHistory
from services.orders.states import OrderStateMachine

log = logging.getLogger(__name__)
POLL_INTERVAL_SECONDS = 2


def deliver_due_orders(now: datetime | None = None) -> int:
    """Deliver every SHIPPED order older than the delay. Returns how many were delivered."""
    # DB timestamps (CURRENT_TIMESTAMP) are naive UTC
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(seconds=settings.AUTO_DELIVER_AFTER_SECONDS)
    delivered = 0
    with SessionLocal() as db:
        orders = db.scalars(select(Order).where(Order.status == OrderStatus.SHIPPED.value)).all()
        for order in orders:
            shipped_at = max((h.created_at for h in order.history
                              if h.to_status == OrderStatus.SHIPPED.value), default=None)
            if shipped_at is None or shipped_at > cutoff:
                continue
            OrderStateMachine(order, db).apply("deliver", note="Auto-delivered by courier simulation")
            delivered += 1
        if delivered:
            db.commit()
    return delivered


async def auto_delivery_loop() -> None:
    while True:
        try:
            count = await asyncio.to_thread(deliver_due_orders)
            if count:
                log.info("Auto-delivered %d order(s)", count)
        except Exception:                    # never let the loop die
            log.exception("Auto-delivery failed")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
