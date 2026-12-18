# E-commerce logic: carts, orders, payments

How a product becomes a paid, delivered order. Read this together with `NOTIFICATIONS.md` (what happens *after* each step).

---

## 1. The big picture

```
 CART                    CHECKOUT                                    FULFILMENT
 ─────                   ────────                                    ──────────
 add / change / remove → build order → reserve stock → pay → commit → ship → deliver
 (CartService)           (Builder)    (Inventory)   (Gateway) (State machine)
                                   └────── all inside ONE transaction ──────┘
```

| Step | Code | Pattern |
|---|---|---|
| Cart | `services/cart.py` | – |
| Price and discount | `services/pricing.py` | Strategy |
| Build the order | `services/orders/builder.py` | Builder |
| Reserve stock | `services/inventory.py` | – |
| Take money | `services/payments/` | Factory, Adapter, Decorator |
| Status rules | `services/orders/states.py` | State |
| Orchestration | `services/orders/checkout.py` | Facade |
| Side effects | `core/events.py`, `services/event_handlers.py` | Observer |

---

## 2. Carts

**Files:** `models/carts.py`, `repositories/carts.py`, `services/cart.py`

- A cart has no header table. Each `cart_items` row is `(user_id, product_id, quantity)`.
- The primary key is the **pair** `(user_id, product_id)`, so a user can't have two rows for one product. Adding it again increases `quantity`.
- A DB `CHECK (quantity > 0)` backs this up.

`CartService.add()` runs these steps:

1. The product must exist.
2. `new_quantity = already in cart + requested`.
3. Check the limits: at most **10** per item, and not more than the current stock.
4. Update the row or insert a new one.
5. Commit.

**The cart does not reserve stock.** It only *checks* it, so two people can have the last item in their carts. The real stock decrement happens at checkout (section 4), and only one of them wins.

`CartView` is a small read model with `.total` and `.item_count`, so templates and the API get the totals without extra queries.

---

## 3. Pricing (discounts and shipping)

**File:** `services/pricing.py`. Each rule is a small class with the same method (**Strategy**).

**Discount**, chosen by `resolve_discount()`:

1. If a promo code was sent, look it up in `PROMO_CODES`. An unknown code raises `ValidationError`.
2. Otherwise, if the cart has 3 or more items, apply `BulkDiscount` (3%).
3. Otherwise, `NoDiscount`.

| Code | Rule |
|---|---|
| `STUDENT10` | 10%, max 50 000 ₸ |
| `WELCOME5000` | 5 000 ₸ off, needs a subtotal of at least 50 000 ₸ |
| `IITU2026` | 15%, max 100 000 ₸ |

**Shipping**, chosen by `get_shipping_strategy()`:

| Method | Cost |
|---|---|
| `standard` | 0 if subtotal after discount is at least 10 000 ₸, else 1 500 ₸ |
| `express` | 3 000 ₸ |
| `pickup` | 0 (no address needed) |

**Formula:**
```
total = subtotal − discount + shipping_cost
```
Money is stored as **integer tenge** everywhere (no floats).

---

## 4. Orders

### Data shape

```
Order ──┬── OrderItem[]            (snapshot: product_name, price_at_purchase, quantity)
        ├── Payment[]              (one row per charge or refund)
        └── OrderStatusHistory[]   (timeline: from → to, who, note)
```

- `OrderItem` **copies** the name and price at purchase time. If the product price changes next week, old orders stay correct.
- `OrderItem.product_id` is `ON DELETE SET NULL`, so deleting a product doesn't destroy order history.
- A refund is a `Payment` row with a **negative amount**.

### Status lifecycle (State pattern, `services/orders/states.py`)

```
PENDING ──pay──▶ PAID ──ship──▶ SHIPPED ──deliver──▶ DELIVERED
   │               │
   └────cancel─────┴──────────▶ CANCELLED
```

- Each status is a class that implements **only the actions legal in that status**. Anything else raises `InvalidTransitionError` (HTTP 409).
- `OrderStateMachine.move_to()` is the single place where a status changes. It updates `order.status`, adds a history row and publishes `OrderStatusChanged` (plus `OrderCancelled` when relevant).
- Who may do what (`OrderService.change_status`): **customers** may only `cancel` their own order. **Staff** (manager/admin) may do any action the current state allows.
- Customers can only load their own orders (`OrderRepository.get_for_user`). This prevents IDOR, where one user opens another's `/orders/<id>`.

### Courier simulation (`services/orders/auto_delivery.py`)

A background task started in `main.py` checks every 2 seconds for `SHIPPED` orders older than `AUTO_DELIVER_AFTER_SECONDS` (default 40) and delivers them through the state machine. The shipped time is read from the history table, so a server restart doesn't lose the timer.

---

## 5. Checkout, step by step

Entry points: `POST /api/orders` (REST) and `POST /checkout` (web). Both call `CheckoutFacade.place_order()` in `services/orders/checkout.py`.

```
 1. BUILD     OrderBuilder: snapshot cart → items, run discount + shipping strategies
 2. RESERVE   InventoryService.reserve: UPDATE products SET stock = stock − q WHERE stock ≥ q
 3. SAVE      orders.add(order) → flush, so the order gets an id (not committed yet)
 4. PAY       PaymentGatewayFactory.create(method).charge(...)
 5. DECLINED? rollback everything, publish PaymentFailed, raise PaymentError
 6. SUCCESS   add Payment row; if status is SUCCEEDED → state machine "pay" (PENDING → PAID)
 7. FINISH    clear cart → COMMIT → publish OrderPlaced → audit log
```

**Why it is safe:**

- Steps 2 to 7 happen in **one DB transaction**. If payment fails, `rollback()` also undoes the stock decrement, with no manual cleanup.
- The stock decrement is **one atomic SQL statement** with `WHERE stock_quantity >= :q`. If two customers buy the last item at the same time, only one `UPDATE` matches a row. The other gets "no longer has enough stock".
- **Cash on delivery:** the payment result is `PENDING`, so the order stays `PENDING` until staff handle it.

`CheckoutFacade.preview()` builds the order **without saving**. The checkout page uses it to show the totals before the user presses "Place order".

---

## 6. Payments (`services/payments/`)

**Problem:** Kaspi and card processors have completely different SDKs, and checkout must not care.

```
checkout ─▶ PaymentGateway (interface: charge / refund)
                 ▲
   LoggingPaymentGateway            ← Decorator: logs each call
     └ RetryingPaymentGateway       ← Decorator: retries up to 3× (50 ms, 100 ms, 200 ms)
         └ KaspiPayAdapter          ← Adapter: ₸ → tiyn, dict → PaymentResult
             └ KaspiPaySDK          ← "third-party" code we can't change (simulated)
```

| Piece | File | Job |
|---|---|---|
| `PaymentGateway` | `base.py` | The interface: `charge()` and `refund()`. Checkout depends only on this |
| Adapters | `adapters.py` | Translate our interface to each provider's units, errors and result format |
| `providers.py` | | Simulated SDKs. `fail_next_calls` and `decline_above` are test hooks |
| Decorators | `decorators.py` | Retry (only for `TransientPaymentError`) and logging |
| `PaymentGatewayFactory` | `factory.py` | `create("kaspi")` builds the full decorated stack. The bottom of the file registers each method |

**Business decline vs. transient error:**

- A **decline** (e.g. card declined) is returned as `PaymentResult(success=False)`. It is not retried.
- A **transient error** (timeout, 503) is raised as `TransientPaymentError` by the adapter. The Retry decorator catches it. If all 3 attempts fail, it returns a failed result.

**Adding a provider:** write a new adapter class, then add one `PaymentGatewayFactory.register(...)` line. Checkout doesn't change.

---

## 7. Cancellation

`PENDING` or `PAID` order → `cancel` → `move_to(CANCELLED)` publishes `OrderCancelled`. Two **critical** handlers react (`services/event_handlers.py`):

1. `restock_on_cancel` → `InventoryService.release()` gives the stock back.
2. `refund_on_cancel` → for each successful payment, call `gateway.refund()` and add a negative `Payment` row.

Because they are critical, if either fails the whole cancel is rolled back, so you never end up with a cancelled order and no refund.

---

## 8. Common questions

| Question | Answer |
|---|---|
| Where is the order total calculated? | `OrderBuilder.build()` |
| Where does stock go down? | `ProductRepository.decrement_stock`, called from `InventoryService.reserve` during checkout |
| Where does a status change get recorded? | `OrderStateMachine.move_to` → `OrderStatusHistory` |
| Why can't I cancel a shipped order? | `ShippedState` doesn't define `cancel()`, so the base class raises |
| Where do I add a promo code? | `PROMO_CODES` in `services/pricing.py` |
| Why store `price_at_purchase`? | Product prices change. Orders must not |
| What stops a double charge on a retry? | Nothing. Idempotency keys were removed, so a repeated `POST /api/orders` creates a second order |
