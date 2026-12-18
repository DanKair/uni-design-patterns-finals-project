from fastapi import APIRouter, status

from core.dependencies import CartSvc, CheckoutSvc, Client, CurrentUser, OrderSvc, StaffUser
from schemas.orders import (CartAddRequest, CartResponse, CheckoutRequestSchema, OrderResponse,
                            OrderStatusChangeRequest)
from services.orders.checkout import CheckoutRequest

router = APIRouter(prefix="/api", tags=["API · Cart & Orders"])


# ---------------------------------------------------------------- cart
@router.get("/cart", response_model=CartResponse)
def api_get_cart(current: CurrentUser, carts: CartSvc):
    return carts.get_cart(current.user.id)


@router.post("/cart", response_model=CartResponse)
def api_add_to_cart(body: CartAddRequest, current: CurrentUser, carts: CartSvc):
    carts.add(current.user.id, body.product_id, body.quantity)
    return carts.get_cart(current.user.id)


@router.delete("/cart/{product_id}", response_model=CartResponse)
def api_remove_from_cart(product_id: int, current: CurrentUser, carts: CartSvc):
    carts.remove(current.user.id, product_id)
    return carts.get_cart(current.user.id)


# ---------------------------------------------------------------- checkout
@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def api_checkout(body: CheckoutRequestSchema, current: CurrentUser, checkout: CheckoutSvc, client: Client):
    """Places an order from the cart (CheckoutFacade)."""
    return checkout.place_order(current.user, CheckoutRequest(
        address=body.shipping_address, shipping_method=body.shipping_method,
        payment_method=body.payment_method, promo_code=body.promo_code, comment=body.comment,
    ), ip=client.ip)


@router.get("/orders", response_model=list[OrderResponse])
def api_order_history(current: CurrentUser, orders: OrderSvc):
    return orders.history(current.user.id)


@router.get("/orders/{order_id}", response_model=OrderResponse)
def api_get_order(order_id: int, current: CurrentUser, orders: OrderSvc):
    return orders.get_for_user(order_id, current.user)


@router.post("/orders/{order_id}/status", response_model=OrderResponse)
def api_change_order_status(order_id: int, body: OrderStatusChangeRequest, current: CurrentUser,
                            orders: OrderSvc, client: Client):
    """Customers may `cancel` their own order; staff may pay / ship / deliver / cancel (State pattern)."""
    return orders.change_status(order_id, body.action, current.user, note=body.note, ip=client.ip)


@router.get("/admin/orders", response_model=list[OrderResponse], tags=["API · Admin"])
def api_all_orders(_staff: StaffUser, orders: OrderSvc, status_filter: str = ""):
    return orders.all_orders(status_filter)
