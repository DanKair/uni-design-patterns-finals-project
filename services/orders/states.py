"""
PATTERN: State (Behavioral)

Problem: what you may do with an order depends on its status. A PENDING order
can be paid or cancelled; a SHIPPED order can only be delivered; a DELIVERED
order can't change at all. Writing this as `if status == ... elif ...` in every
method spreads the rules everywhere and invites bugs ("shipping a cancelled order").

Solution: one class per status. Each class implements only the actions that are
legal in that status; everything else raises InvalidTransitionError (inherited
default). The OrderStateMachine (the "context") delegates to the current state.

    PENDING ──pay──▶ PAID ──ship──▶ SHIPPED ──deliver──▶ DELIVERED
       │               │
       └────cancel─────┴──────▶ CANCELLED
"""
from typing import Optional

from sqlalchemy.orm import Session

from core.events import OrderCancelled, OrderStatusChanged, event_bus
from exceptions.domain import InvalidTransitionError
from models.orders import Order, OrderStatus, OrderStatusHistory


class OrderState:
    """Base state: every action is forbidden unless a subclass allows it."""
    status: OrderStatus
    # Which actions each role sees as buttons in the UI
    actions: tuple[str, ...] = ()

    def pay(self, machine: "OrderStateMachine") -> None:
        self._forbid("pay")

    def ship(self, machine: "OrderStateMachine") -> None:
        self._forbid("ship")

    def deliver(self, machine: "OrderStateMachine") -> None:
        self._forbid("deliver")

    def cancel(self, machine: "OrderStateMachine") -> None:
        self._forbid("cancel")

    def _forbid(self, action: str) -> None:
        raise InvalidTransitionError(f"Cannot {action} an order that is {self.status.value}")


class PendingState(OrderState):
    status = OrderStatus.PENDING
    actions = ("pay", "cancel")

    def pay(self, machine):
        machine.move_to(OrderStatus.PAID)

    def cancel(self, machine):
        machine.move_to(OrderStatus.CANCELLED)


class PaidState(OrderState):
    status = OrderStatus.PAID
    actions = ("ship", "cancel")

    def ship(self, machine):
        machine.move_to(OrderStatus.SHIPPED)

    def cancel(self, machine):
        # Refund happens in the PaymentRefundHandler subscribed to OrderCancelled
        machine.move_to(OrderStatus.CANCELLED)


class ShippedState(OrderState):
    status = OrderStatus.SHIPPED
    actions = ("deliver",)

    def deliver(self, machine):
        machine.move_to(OrderStatus.DELIVERED)


class DeliveredState(OrderState):
    status = OrderStatus.DELIVERED       # final state: no actions


class CancelledState(OrderState):
    status = OrderStatus.CANCELLED       # final state: no actions


STATES: dict[str, OrderState] = {s.status.value: s for s in
                                 (PendingState(), PaidState(), ShippedState(), DeliveredState(), CancelledState())}

# Customers may only cancel their own order, and only before it ships
CUSTOMER_ACTIONS = {"cancel"}


class OrderStateMachine:
    """The 'context' of the State pattern. Wraps an Order and its current state object."""

    def __init__(self, order: Order, db: Session, actor_id: Optional[int] = None):
        self.order = order
        self.db = db
        self.actor_id = actor_id
        self.note: Optional[str] = None

    @property
    def state(self) -> OrderState:
        return STATES[self.order.status]

    def available_actions(self) -> tuple[str, ...]:
        return self.state.actions

    def apply(self, action: str, note: Optional[str] = None) -> Order:
        """Entry point: machine.apply("ship") -> delegates to the current state's ship()."""
        if action not in ("pay", "ship", "deliver", "cancel"):
            raise InvalidTransitionError(f"Unknown action: {action}")
        self.note = note
        getattr(self.state, action)(self)
        return self.order

    def move_to(self, new_status: OrderStatus) -> None:
        """Called by state objects only. Records history and publishes domain events."""
        old_status = self.order.status
        self.order.status = new_status.value
        self.order.history.append(OrderStatusHistory(
            from_status=old_status, to_status=new_status.value,
            changed_by=self.actor_id, note=self.note,
        ))
        self.db.flush()

        event_bus.publish(OrderStatusChanged(order_id=self.order.id, user_id=self.order.user_id,
                                             from_status=old_status, to_status=new_status.value,
                                             actor_id=self.actor_id), self.db)
        if new_status == OrderStatus.CANCELLED:
            event_bus.publish(OrderCancelled(order_id=self.order.id, user_id=self.order.user_id,
                                             previous_status=old_status), self.db)
