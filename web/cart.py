"""Cart, checkout, orders and notifications pages (signed-in users)."""
from fastapi import APIRouter, Form, Request

from core.dependencies import CartSvc, CheckoutSvc, Client, NotificationSvc, OrderSvc
from core.web import AuthPage, redirect, safe_next
from exceptions.domain import AppError
from services.orders.checkout import CheckoutRequest
from services.payments.base import PaymentMethod
from services.pricing import PROMO_CODES, SHIPPING_STRATEGIES

router = APIRouter(tags=["Web · Cart & Orders"], include_in_schema=False)

PAYMENT_LABELS = {
    PaymentMethod.KASPI.value: ("Kaspi Pay", "Invoice to your Kaspi app"),
    PaymentMethod.CARD.value: ("Bank card", "Visa / Mastercard"),
    PaymentMethod.CASH.value: ("On delivery", "Cash or card to the courier"),
}


def _back(request: Request, default: str = "/cart") -> str:
    """Return to the page the form was submitted from (only if it's our own site)."""
    referer = request.headers.get("referer", "")
    base = str(request.base_url)
    return safe_next("/" + referer[len(base):] if referer.startswith(base) else default, default)


# ---------------------------------------------------------------- cart
@router.get("/cart")
def view_cart(page: AuthPage, carts: CartSvc):
    return page.render("cart/cart.html", cart=carts.get_cart(page.user.id))


@router.post("/cart/add/{product_id}")
def add_to_cart(product_id: int, page: AuthPage, carts: CartSvc, quantity: int = Form(1)):
    try:
        carts.add(page.user.id, product_id, quantity)
    except AppError as error:
        return redirect(_back(page.request), error.message, "error")
    return redirect(_back(page.request), "Added to cart.")


@router.post("/cart/update/{product_id}")
def update_cart(product_id: int, page: AuthPage, carts: CartSvc, quantity: int = Form(...)):
    try:
        carts.set_quantity(page.user.id, product_id, quantity)
    except AppError as error:
        return redirect("/cart", error.message, "error")
    return redirect("/cart")


@router.post("/cart/remove/{product_id}")
def remove_from_cart(product_id: int, page: AuthPage, carts: CartSvc):
    carts.remove(page.user.id, product_id)
    return redirect("/cart", "Item removed.", "info")


# ---------------------------------------------------------------- checkout
@router.get("/checkout")
def checkout_page(page: AuthPage, carts: CartSvc, checkout: CheckoutSvc,
                  shipping: str = "standard", payment: str = "kaspi", promo: str = "", address: str = ""):
    """Shows options + a live price breakdown (built by the Facade WITHOUT saving)."""
    cart = carts.get_cart(page.user.id)
    if not cart.items:
        return redirect("/cart", "Your cart is empty.", "info")

    preview, promo_error = None, None
    request = CheckoutRequest(address=address or "preview address", shipping_method=shipping,
                              payment_method=payment, promo_code=promo)
    try:
        preview = checkout.preview(page.user, request)
    except AppError as error:
        promo_error = error.message
        preview = checkout.preview(page.user, CheckoutRequest(
            address="preview address", shipping_method=shipping if shipping in SHIPPING_STRATEGIES else "standard",
            payment_method="kaspi"))

    return page.render("cart/checkout.html", cart=cart, preview=preview, promo=promo, promo_error=promo_error,
                       shipping=shipping, payment=payment, address=address,
                       shipping_options=SHIPPING_STRATEGIES, payment_options=PAYMENT_LABELS,
                       promo_codes=PROMO_CODES)


@router.post("/checkout")
def place_order(page: AuthPage, checkout: CheckoutSvc, client: Client,
                address: str = Form(""), shipping: str = Form("standard"), payment: str = Form("kaspi"),
                promo: str = Form(""), comment: str = Form("")):
    try:
        order = checkout.place_order(page.user, CheckoutRequest(
            address=address, shipping_method=shipping, payment_method=payment,
            promo_code=promo or None, comment=comment), ip=client.ip)
    except AppError as error:
        query = f"?shipping={shipping}&payment={payment}&promo={promo}&address={address}"
        return redirect(f"/checkout{query}", error.message, "error")
    return redirect(f"/orders/{order.id}", "Order placed successfully!")


# ---------------------------------------------------------------- orders
@router.get("/orders")
def order_history(page: AuthPage, orders: OrderSvc):
    return page.render("orders/list.html", orders=orders.history(page.user.id))


@router.get("/orders/{order_id}")
def order_detail(order_id: int, page: AuthPage, orders: OrderSvc):
    order = orders.get_for_user(order_id, page.user)
    return page.render("orders/detail.html", order=order,
                       actions=orders.available_actions(order, page.user))


@router.post("/orders/{order_id}/status")
def change_order_status(order_id: int, page: AuthPage, orders: OrderSvc, client: Client,
                        action: str = Form(...), note: str = Form("")):
    try:
        orders.change_status(order_id, action, page.user, note=note or None, ip=client.ip)
    except AppError as error:
        return redirect(_back(page.request, f"/orders/{order_id}"), error.message, "error")
    done = {"pay": "marked as paid", "ship": "marked as shipped", "deliver": "marked as delivered",
            "cancel": "cancelled"}[action]
    return redirect(_back(page.request, f"/orders/{order_id}"), f"Order #{order_id} {done}.")


# ---------------------------------------------------------------- notifications
@router.get("/notifications")
def notifications(page: AuthPage, service: NotificationSvc):
    items = service.list_for(page.user.id)
    response = page.render("notifications.html", notifications=items)
    service.mark_all_read(page.user.id)
    return response
