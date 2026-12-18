"""Order queries + status changes (customers cancel, staff move orders through fulfilment)."""
from typing import Optional

from sqlalchemy.orm import Session

from exceptions.domain import ForbiddenError, NotFoundError
from models.orders import Order
from models.users import User
from repositories.orders import OrderRepository
from services.audit import AuditService
from services.orders.states import CUSTOMER_ACTIONS, OrderStateMachine


class OrderService:
    def __init__(self, db: Session):
        self.db = db
        self.orders = OrderRepository(db)
        self.audit = AuditService(db)

    def history(self, user_id: int):
        return self.orders.for_user(user_id)

    def get_for_user(self, order_id: int, user: User) -> Order:
        # Staff may open any order; customers only their own (IDOR protection)
        order = self.orders.get(order_id) if user.is_staff else self.orders.get_for_user(order_id, user.id)
        if order is None:
            raise NotFoundError("Order not found")
        return order

    def all_orders(self, status: str = ""):
        return self.orders.all_orders(status)

    def available_actions(self, order: Order, user: User) -> tuple[str, ...]:
        actions = OrderStateMachine(order, self.db).available_actions()
        if user.is_staff:
            return actions
        return tuple(a for a in actions if a in CUSTOMER_ACTIONS) if order.user_id == user.id else ()

    def change_status(self, order_id: int, action: str, actor: User,
                      note: Optional[str] = None, ip: Optional[str] = None) -> Order:
        """
        Algorithm FLOW:
        1. Load the order (owner check for customers).
        2. Customers may only 'cancel'; staff may do any action the current STATE allows.
        3. OrderStateMachine validates the transition, records history and publishes events
           (refund, restock, notifications happen in event handlers).
        4. Commit + audit.
        """
        order = self.get_for_user(order_id, actor)
        if not actor.is_staff and action not in CUSTOMER_ACTIONS:
            raise ForbiddenError("Only staff can change the order status")

        old_status = order.status
        OrderStateMachine(order, self.db, actor_id=actor.id).apply(action, note=note)
        self.db.commit()
        self.audit.log("order.status_changed", user_id=actor.id, ip=ip, order_id=order.id,
                       from_status=old_status, to_status=order.status)
        return order
