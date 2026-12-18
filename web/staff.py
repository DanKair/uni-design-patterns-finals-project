"""
Staff back-office (manager + admin): product management and order fulfilment.
The product screens are the direct equivalent of Lab 12's list/add/edit/delete pages.
"""
from fastapi import APIRouter, Request
from pydantic import ValidationError as PydanticValidationError

from core.dependencies import AuditSvc, Client, IpBlacklistSvc, OrderSvc, ProductSvc
from core.web import AdminPage, StaffPage, redirect
from exceptions.domain import AppError
from models.orders import OrderStatus
from schemas.admin import BlockIpRequest
from schemas.products import ProductCreate
from services.orders.states import STATES

router = APIRouter(tags=["Web · Back-office"], include_in_schema=False)

FIELDS = ("name", "brand", "category_id", "price", "old_price", "stock_quantity",
          "description", "specs", "image_url")


async def _read_product_form(request: Request) -> dict:
    form = await request.form()
    return {key: str(form.get(key, "")).strip() for key in FIELDS}


def _parse_product(form: dict) -> dict:
    """Form strings -> validated dict (reuses the API's Pydantic schema = one set of rules)."""
    specs = {}
    for line in form["specs"].splitlines():  # "Key: Value" per line
        if ":" in line:
            key, value = line.split(":", 1)
            if key.strip():
                specs[key.strip()] = value.strip()
    data = ProductCreate(
        name=form["name"], brand=form["brand"], category_id=form["category_id"] or 0,
        price=form["price"] or 0, old_price=form["old_price"] or None,
        stock_quantity=form["stock_quantity"] or 0, description=form["description"],
        specs=specs, image_url=form["image_url"] or None,
    )
    return data.model_dump()


def _error_text(error: Exception) -> str:
    if isinstance(error, PydanticValidationError):
        first = error.errors()[0]
        field = first["loc"][-1] if first.get("loc") else ""
        return f"{str(field).replace('_', ' ').capitalize()}: {first['msg']}"
    return getattr(error, "message", str(error))


# ---------------------------------------------------------------- products
@router.get("/admin/products")
def list_products(page: StaffPage, products: ProductSvc):
    return page.render("admin/products.html", products=products.catalog(sort="new"))


@router.get("/admin/products/new")
def new_product_form(page: StaffPage):
    return page.render("admin/product_form.html", form={}, mode="new")


@router.post("/admin/products/new")
async def create_product(page: StaffPage, products: ProductSvc):
    form = await _read_product_form(page.request)
    try:
        product = products.create(_parse_product(form))
    except (PydanticValidationError, AppError) as error:
        return page.render("admin/product_form.html", status_code=422, form=form, mode="new",
                           error=_error_text(error))
    return redirect("/admin/products", f"Product #{product.id} created.")


@router.get("/admin/products/{product_id}/edit")
def edit_product_form(product_id: int, page: StaffPage, products: ProductSvc):
    product = products.get_by_id(product_id)
    form = {key: getattr(product, key) for key in FIELDS if key != "specs"}
    form["specs"] = products.specs_to_text(product)
    return page.render("admin/product_form.html", form=form, mode="edit", product_id=product_id)


@router.post("/admin/products/{product_id}/edit")
async def update_product(product_id: int, page: StaffPage, products: ProductSvc):
    form = await _read_product_form(page.request)
    try:
        products.update(product_id, _parse_product(form))
    except (PydanticValidationError, AppError) as error:
        return page.render("admin/product_form.html", status_code=422, form=form, mode="edit",
                           product_id=product_id, error=_error_text(error))
    return redirect("/admin/products", "Product updated.")


@router.post("/admin/products/{product_id}/delete")
def delete_product(product_id: int, page: StaffPage, products: ProductSvc):
    products.delete(product_id)
    return redirect("/admin/products", "Product deleted.", "info")


# ---------------------------------------------------------------- orders board
@router.get("/admin/orders")
def orders_board(page: StaffPage, orders: OrderSvc, status: str = ""):
    all_orders = orders.all_orders(status)
    return page.render("admin/orders.html", orders=all_orders, status=status,
                       statuses=[s.value for s in OrderStatus],
                       actions={o.id: STATES[o.status].actions for o in all_orders})


# ---------------------------------------------------------------- security (admin only)
@router.get("/admin/security")
def security_page(page: AdminPage, ips: IpBlacklistSvc, audit: AuditSvc):
    return page.render("admin/security.html", blocked=ips.list_blocked(), logs=audit.latest(80),
                       my_ip=page.request.state.client_ip)


@router.post("/admin/security/block")
async def block_ip(page: AdminPage, ips: IpBlacklistSvc, audit: AuditSvc, client: Client):
    form = await page.request.form()
    try:
        data = BlockIpRequest(ip=str(form.get("ip", "")), hours=int(form.get("hours") or 24),
                              reason=str(form.get("reason") or "manual"))
    except (PydanticValidationError, ValueError):
        return redirect("/admin/security", "Please enter a valid IP address.", "error")
    if data.ip == client.ip:
        return redirect("/admin/security", "You can't block your own IP address.", "error")
    ips.block(data.ip, data.hours, data.reason)
    audit.log("security.ip_blocked", user_id=page.user.id, ip=client.ip, target=data.ip, hours=data.hours)
    return redirect("/admin/security", f"{data.ip} blocked for {data.hours} h.")


@router.post("/admin/security/unblock/{ip}")
def unblock_ip(ip: str, page: AdminPage, ips: IpBlacklistSvc, audit: AuditSvc, client: Client):
    if ips.unblock(ip):
        audit.log("security.ip_unblocked", user_id=page.user.id, ip=client.ip, target=ip)
        return redirect("/admin/security", f"{ip} unblocked.")
    return redirect("/admin/security", "IP was not blocked.", "info")
