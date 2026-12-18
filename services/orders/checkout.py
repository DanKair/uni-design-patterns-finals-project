"""
PATTERN: Facade (Structural)

Problem: placing an order touches FIVE subsystems — cart, inventory, pricing
(builder + strategies), payments (factory + adapters + decorators) and the order
state machine / event bus. Controllers (web page AND REST API) would each have to
call all of them in the right order and handle rollback correctly.

Solution: `CheckoutFacade.place_order()` is one simple method that hides the whole
workflow. Controllers call ONE thing; the subsystems stay independent and testable.
"""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from core.events import OrderPlaced, PaymentFailed, event_bus
from exceptions.domain import PaymentError, ValidationError
from models.orders import Order
from models.payments import Payment, PaymentStatus
from models.users import User
from repositories.carts import CartRepository
from repositories.orders import OrderRepository
from services.audit import AuditService
from services.inventory import InventoryService
from services.orders.builder import OrderBuilder
from services.orders.states import OrderStateMachine
from services.payments.factory import PaymentGatewayFactory


@dataclass
class CheckoutRequest:
    address: str
    shipping_method: str = "standard"
    payment_method: str = "kaspi"
    promo_code: Optional[str] = None
    comment: Optional[str] = None


class CheckoutFacade:
    def __init__(self, db: Session):
        self.db = db
        self.carts = CartRepository(db)
        self.orders = OrderRepository(db)
        self.inventory = InventoryService(db)
        self.audit = AuditService(db)

    def preview(self, user: User, request: CheckoutRequest) -> Order:
        """Builds the order WITHOUT saving it — used to show totals before 'Place order'."""
        return self._build(user, request)

    def _build(self, user: User, request: CheckoutRequest) -> Order:
        return (OrderBuilder()
                .for_customer(user)
                .with_cart_items(self.carts.items_for(user.id))
                .ship_to(request.address, request.shipping_method)
                .pay_with(request.payment_method)
                .apply_promo(request.promo_code)
                .with_comment(request.comment)
                .build())

    def place_order(self, user: User, request: CheckoutRequest, ip: Optional[str] = None) -> Order:
        """
        Algorithm FLOW (one database transaction):
        1. BUILD    - OrderBuilder snapshots the cart and runs discount/shipping strategies.
        2. RESERVE  - InventoryService atomically decrements stock for every line.
        3. SAVE     - order row gets its id (flush, not yet committed).
        4. PAY      - PaymentGatewayFactory gives the right gateway (adapter+retry+logging).
        5. On decline: ROLLBACK everything (stock comes back automatically), publish
                       PaymentFailed, raise PaymentError.
        6. On success: record the payment, move PENDING -> PAID via the State machine
                       (cash stays PENDING until the courier collects it).
        7. CLEAR the cart, COMMIT, publish OrderPlaced (notifications etc.).
        """
        order = self._build(user, request)

        try:
            self.inventory.reserve([(i.product_id, i.quantity, i.product_name) for i in order.items])
            self.orders.add(order)

            gateway = PaymentGatewayFactory.create(order.payment_method)
            result = gateway.charge(amount=order.total, order_reference=f"EM-{order.id}",
                                    customer_phone=user.phone)
            if not result.success:
                raise PaymentError(result.error or "Payment was declined")

            order.payments.append(Payment(provider=gateway.name, status=result.status,
                                          amount=order.total, transaction_id=result.transaction_id,
                                          attempts=result.attempts))
            if result.status == PaymentStatus.SUCCEEDED.value:
                OrderStateMachine(order, self.db, actor_id=user.id).apply("pay", note=f"Paid via {gateway.name}")

            self.carts.clear(user.id)
            self.db.commit()
        except PaymentError as error:
            self.db.rollback()
            event_bus.publish(PaymentFailed(user_id=user.id, amount=order.total,
                                            provider=order.payment_method, reason=error.message), self.db)
            self.audit.log("payment.failed", user_id=user.id, ip=ip, amount=order.total,
                           provider=order.payment_method, reason=error.message)
            raise
        except ValidationError:
            self.db.rollback()
            raise

        event_bus.publish(OrderPlaced(order_id=order.id, user_id=user.id, total=order.total), self.db)
        self.audit.log("order.placed", user_id=user.id, ip=ip, order_id=order.id, total=order.total,
                       payment=order.payment_method)
        return order
