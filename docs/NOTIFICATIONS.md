# Notifications

How ElectroMarket tells users (and staff) that something happened.

**The key idea:** order code never calls the notification service directly. It *announces an event*, and notifications are one of several things that react to it.

---

## 1. Files at a glance

| File | Role |
|---|---|
| `core/events.py` | Event classes + `EventBus` (publish / subscribe) |
| `services/event_handlers.py` | **The map of all reactions.** Functions that run when an event is published, plus the wiring at the bottom |
| `services/notifications/service.py` | `NotificationService` – "send this message to this user" |
| `services/notifications/channels.py` | One class per channel (in-app, email, SMS) + `NotificationChannelFactory` |
| `models/notifications.py` | `Notification` table – one row per message per channel |
| `repositories/misc.py` | `NotificationRepository` – queries for the bell icon |
| `web/cart.py` (`/notifications`) | The notifications page |
| `core/web.py` | Puts `unread_count` into every rendered page (the bell badge) |

---

## 2. The three layers

```
 1. EVENT            something happened            OrderPlaced, OrderStatusChanged, ...
        │
 2. HANDLER          what do we do about it?       notify_order_placed(event, db)
        │
 3. SERVICE+CHANNEL  how do we tell the user?      NotificationService → InAppChannel / EmailChannel
        │
 4. DB ROW           Notification(user_id, channel, title, body, is_read)
```

### Layer 1: events (`core/events.py`)

Events are small frozen dataclasses that carry only ids and numbers:

| Event | Published by | When |
|---|---|---|
| `OrderPlaced` | `CheckoutFacade.place_order` | After the order was committed |
| `OrderStatusChanged` | `OrderStateMachine.move_to` | Every status change |
| `OrderCancelled` | `OrderStateMachine.move_to` | Status becomes `cancelled` |
| `PaymentFailed` | `CheckoutFacade.place_order` | Payment declined (after rollback) |
| `LowStock` | `InventoryService.reserve` | Stock drops to 3 or fewer |

`EventBus` is just a dictionary: `event type → list of handler functions`.

```python
bus.subscribe(OrderPlaced, notify_order_placed)   # register once at startup
bus.publish(OrderPlaced(order_id=7, ...), db)     # runs every handler for that type
```

It is **synchronous and in-process**: `publish()` returns only after all handlers finished, and handlers share the caller's DB session.

### Layer 2: handlers (`services/event_handlers.py`)

| Event | Handler | Critical? | What it does |
|---|---|---|---|
| `OrderPlaced` | `notify_order_placed` | no | "Order #7 placed" to the customer |
| `OrderStatusChanged` | `notify_status_changed` | no | "Shipped / delivered / cancelled" message |
| `PaymentFailed` | `notify_payment_failed` | no | In-app message "payment failed, cart is saved" |
| `LowStock` | `alert_staff_low_stock` | no | In-app message to every manager and admin |
| `OrderCancelled` | `restock_on_cancel`, `refund_on_cancel` | **yes** | Not notifications. Return stock and refund |

**`critical` flag** (set in `register_event_handlers`):

- `critical=False` (notifications): if the handler crashes, the error is logged and ignored. A broken email server must never block checkout.
- `critical=True` (restock/refund): if the handler crashes, the exception propagates and the whole operation rolls back.

Small details worth knowing:

- `notify_status_changed` skips the automatic `PENDING → PAID` that happens during checkout (`actor_id == user_id`), because "Order placed" already covers it.
- `notify_order_placed` and `notify_payment_failed` call `db.commit()` themselves. `notify_status_changed` and `alert_staff_low_stock` do not, because the caller commits afterwards.

### Layer 3: service and channels

`NotificationService.notify(user, title, body, channels=("in_app", "email"))` loops over the channel names. For each one:

```python
NotificationChannelFactory.create(name, db).send(user, title, body)
```

It is wrapped in `try/except`, so **one failing channel never blocks the others**.

`NotificationChannel.send()` is a **Template Method**: the same four steps for every channel.

```
1. _format()    channel-specific text   (email adds a greeting, SMS is cut to 160 chars)
2. _deliver()   channel-specific sending
3. save a Notification row               (same for all)
4. log it                                (same for all)
```

| Channel | `_deliver` | Notes |
|---|---|---|
| `in_app` | does nothing | The DB row *is* the delivery. The bell icon reads it |
| `email` | logs a line | Simulated. A real project would call SMTP / SendGrid here |
| `sms` | logs a line, raises if user has no phone | Simulated. Not used by default |

---

## 3. Reading notifications (the bell icon)

- `NotificationService.list_for(user_id)` returns the latest 50 rows.
- `unread_count()` counts rows with `is_read = False` **and `channel = "in_app"`**. Email and SMS rows are records only, so they don't inflate the badge.
- `mark_all_read()` is called when the user opens `/notifications`.
- `core/web.py` calls `unread_count()` on every page render, which is how the badge appears in the header.

---

## 4. Worked example: a customer cancels a PAID order

1. `OrderStateMachine.move_to(CANCELLED)` publishes `OrderStatusChanged` and `OrderCancelled`.
2. `notify_status_changed` → `NotificationService.notify(...)` → two rows are inserted (`in_app` + `email`).
3. `restock_on_cancel` and `refund_on_cancel` run (critical, not notifications).
4. `OrderService.change_status` commits. Everything is saved in one transaction.

---

## 5. How to add a new notification

**Example: tell the customer when their order is shipped, by SMS too.**

1. *(Only if no event exists yet)* add an event dataclass in `core/events.py` and publish it from the right place.
2. Write a handler in `services/event_handlers.py`:
   ```python
   def notify_shipped_sms(event: OrderStatusChanged, db):
       if event.to_status == "shipped":
           user = db.get(User, event.user_id)
           NotificationService(db).notify(user, "Order shipped", "On its way!", channels=("sms",))
   ```
3. Subscribe it in `register_event_handlers`:
   ```python
   bus.subscribe(OrderStatusChanged, notify_shipped_sms)
   ```

**To add a new channel** (e.g. Telegram): subclass `NotificationChannel`, implement `_deliver`, and add it to `NotificationChannelFactory._channels`.

---

## 6. Gotchas

- Handlers are registered **once**, in `main.py` lifespan (`register_event_handlers(event_bus)`). If you add a handler but forget to subscribe it, nothing happens and nothing errors.
- Non-critical handler errors are only **logged** (`electromarket.events`). If a notification is missing, check the logs first.
- Because the bus is synchronous, a slow handler slows the HTTP request. A real system would use a message queue (the docstring in `core/events.py` explains the migration path).
- Tests reset the bus with `event_bus.clear()` and re-register handlers.
