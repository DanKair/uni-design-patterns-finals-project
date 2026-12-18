"""
Observer subscribers: the reactions to domain events.

`register_event_handlers()` is called once at startup (main.py lifespan).
Reading this file tells you everything that happens AFTER an event — without
opening the order or payment code.
"""
from sqlalchemy.orm import Session

from core.events import (EventBus, LowStock, OrderCancelled, OrderPlaced,
                         OrderStatusChanged, PaymentFailed)
from models.orders import Order
from models.payments import Payment, PaymentStatus
from models.users import User
from services.inventory import InventoryService
from services.notifications.service import NotificationService
from services.payments.factory import PaymentGatewayFactory

STATUS_MESSAGES = {
    "paid": "Payment received — we're preparing your order.",
    "shipped": "Your order is on its way! The courier will call before arriving.",
    "delivered": "Your order has been delivered. Enjoy your new gadget!",
    "cancelled": "Your order was cancelled. Any payment will be refunded within 1–3 days.",
}


# ---------------------------------------------------------------- inventory (critical)
def restock_on_cancel(event: OrderCancelled, db: Session) -> None:
    order = db.get(Order, event.order_id)
    InventoryService(db).release([(item.product_id, item.quantity) for item in order.items])


# ---------------------------------------------------------------- payments (critical)
def refund_on_cancel(event: OrderCancelled, db: Session) -> None:
    order = db.get(Order, event.order_id)
    paid = [p for p in order.payments if p.status == PaymentStatus.SUCCEEDED.value]
    for payment in paid:
        result = PaymentGatewayFactory.create(payment.provider).refund(
            transaction_id=payment.transaction_id, amount=payment.amount)
        order.payments.append(Payment(provider=payment.provider, status=result.status,
                                      amount=-payment.amount, transaction_id=result.transaction_id))


# ---------------------------------------------------------------- notifications (best effort)
def notify_order_placed(event: OrderPlaced, db: Session) -> None:
    user = db.get(User, event.user_id)
    NotificationService(db).notify(
        user, f"Order #{event.order_id} placed",
        f"Thank you! Order #{event.order_id} for {event.total:,} ₸ has been received.".replace(",", " "))
    db.commit()


def notify_status_changed(event: OrderStatusChanged, db: Session) -> None:
    message = STATUS_MESSAGES.get(event.to_status)
    # Skip the automatic PENDING -> PAID done by the customer at checkout:
    # the "order placed" message already covers it.
    paid_at_checkout = event.to_status == "paid" and event.actor_id == event.user_id
    if message and not paid_at_checkout:
        user = db.get(User, event.user_id)
        NotificationService(db).notify(user, f"Order #{event.order_id}: {event.to_status}", message)


def notify_payment_failed(event: PaymentFailed, db: Session) -> None:
    user = db.get(User, event.user_id)
    NotificationService(db).notify(user, "Payment failed", f"{event.reason}. Your cart is saved — please try again.",
                                   channels=("in_app",))
    db.commit()


def alert_staff_low_stock(event: LowStock, db: Session) -> None:
    NotificationService(db).notify_staff(
        "Low stock", f"“{event.product_name}” has only {event.stock_left} left. Time to reorder.")


def register_event_handlers(bus: EventBus) -> None:
    bus.clear()
    bus.subscribe(OrderCancelled, restock_on_cancel, critical=True)
    bus.subscribe(OrderCancelled, refund_on_cancel, critical=True)
    bus.subscribe(OrderPlaced, notify_order_placed)
    bus.subscribe(OrderStatusChanged, notify_status_changed)
    bus.subscribe(PaymentFailed, notify_payment_failed)
    bus.subscribe(LowStock, alert_staff_low_stock)
