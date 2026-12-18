"""End-to-end order processing: checkout, payments, state transitions, events."""
import uuid

from services.payments.providers import KaspiPaySDK
from tests.conftest import bearer

ADDRESS = "Almaty, Abay ave 10, apt 5"


def _stock(client, pid):
    return client.get(f"/api/products/{pid}").json()["stock_quantity"]


def _add(client, h, pid, qty=1):
    assert client.post("/api/cart", json={"product_id": pid, "quantity": qty}, headers=h).status_code == 200


def test_kaspi_checkout_pays_and_decrements_stock(client, api_user):
    h = bearer(api_user[2]["access_token"])
    before = _stock(client, 3)
    _add(client, h, 3, 2)
    r = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS, "payment_method": "kaspi"})
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "paid"
    assert order["payments"][0]["transaction_id"].startswith("KSP-")
    assert order["total"] == order["subtotal"] - order["discount"] + order["shipping_cost"]
    assert _stock(client, 3) == before - 2
    assert client.get("/api/cart", headers=h).json()["item_count"] == 0


def test_cash_on_delivery_stays_pending(client, api_user):
    h = bearer(api_user[2]["access_token"])
    _add(client, h, 13)
    order = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS, "payment_method": "cash"}).json()
    assert order["status"] == "pending" and order["payments"][0]["status"] == "pending"


def test_transient_failures_are_retried(client, api_user):
    h = bearer(api_user[2]["access_token"])
    _add(client, h, 13)
    KaspiPaySDK.fail_next_calls = 2      # two timeouts, third call succeeds
    order = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS}).json()
    assert order["status"] == "paid" and order["payments"][0]["attempts"] == 3


def test_declined_card_rolls_back_everything(client, api_user):
    h = bearer(api_user[2]["access_token"])
    before = _stock(client, 9)            # LG OLED 899 990 ₸ ×4 > decline limit
    _add(client, h, 9, 4)
    r = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS, "payment_method": "card"})
    assert r.status_code == 402
    assert _stock(client, 9) == before                                    # stock untouched
    assert client.get("/api/cart", headers=h).json()["item_count"] == 4   # cart kept
    assert client.get("/api/orders", headers=h).json() == []              # no order


def test_promo_code_and_shipping_strategy(client, api_user):
    h = bearer(api_user[2]["access_token"])
    _add(client, h, 13)                    # JBL 69 990
    order = client.post("/api/orders", headers=h, json={
        "shipping_address": ADDRESS, "promo_code": "student10", "shipping_method": "express"}).json()
    assert order["discount"] == 6999 and order["shipping_cost"] == 3000 and order["promo_code"] == "STUDENT10"


def test_unknown_promo_code_rejected(client, api_user):
    h = bearer(api_user[2]["access_token"])
    _add(client, h, 13)
    r = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS, "promo_code": "FREEIPHONE"})
    assert r.status_code == 422


def test_customer_cancel_restocks_refunds_and_notifies(client, api_user):
    h = bearer(api_user[2]["access_token"])
    before = _stock(client, 13)
    _add(client, h, 13, 2)
    order = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS}).json()
    r = client.post(f"/api/orders/{order['id']}/status", headers=h, json={"action": "cancel"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert _stock(client, 13) == before                                     # Observer: restock
    assert [p["status"] for p in r.json()["payments"]] == ["succeeded", "refunded"]  # Observer: refund


def test_customer_cannot_ship_but_staff_can_complete_flow(client, api_user, manager_tokens):
    h = bearer(api_user[2]["access_token"])
    m = bearer(manager_tokens["access_token"])
    _add(client, h, 13)
    oid = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS}).json()["id"]

    assert client.post(f"/api/orders/{oid}/status", headers=h, json={"action": "ship"}).status_code == 403
    assert client.post(f"/api/orders/{oid}/status", headers=m, json={"action": "ship"}).json()["status"] == "shipped"
    # State pattern: a shipped order can't be cancelled any more
    assert client.post(f"/api/orders/{oid}/status", headers=m, json={"action": "cancel"}).status_code == 409
    done = client.post(f"/api/orders/{oid}/status", headers=m, json={"action": "deliver"}).json()
    assert done["status"] == "delivered"
    assert [x["to_status"] for x in done["history"]] == ["paid", "shipped", "delivered"]


def test_user_cannot_see_someone_elses_order(client, api_user, admin_tokens):
    h = bearer(api_user[2]["access_token"])
    _add(client, h, 13)
    oid = client.post("/api/orders", headers=h, json={"shipping_address": ADDRESS}).json()["id"]
    client.post("/api/auth/register", json={"email": "other@test.kz", "full_name": "Oth Er",
                                                    "password": "Passw0rd123", "password_confirm": "Passw0rd123"})
    tokens = client.post("/api/auth/login", data={"username": "other@test.kz", "password": "Passw0rd123"}).json()
    assert client.get(f"/api/orders/{oid}", headers=bearer(tokens["access_token"])).status_code == 404
    assert client.get(f"/api/orders/{oid}", headers=bearer(admin_tokens["access_token"])).status_code == 200


def test_product_management_permissions(client, api_user, manager_tokens):
    body = {"name": "Test Phone", "brand": "Acme", "category_id": 1, "price": 100000,
            "old_price": 120000, "stock_quantity": 5, "specs": {"RAM": "8 GB"}}
    assert client.post("/api/products", json=body, headers=bearer(api_user[2]["access_token"])).status_code == 403
    m = bearer(manager_tokens["access_token"])
    created = client.post("/api/products", json=body, headers=m)
    assert created.status_code == 201 and created.json()["discount_percent"] == 17
    bad = client.put(f"/api/products/{created.json()['id']}", headers=m, json={**body, "old_price": 50})
    assert bad.status_code == 422
    assert client.delete(f"/api/products/{created.json()['id']}", headers=m).status_code == 204


def test_html_pages_render(client):
    for url in ["/", "/catalog", "/catalog?q=iphone&sort=price_asc", "/products/1", "/auth/login", "/auth/register"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/products/99999").status_code == 404
