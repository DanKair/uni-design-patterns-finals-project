# Design Patterns & Architecture — ElectroMarket

Topic 1: **Microservices-Based E-Commerce Platform**. The brief is to design a scalable e-commerce system that uses multiple design patterns for order processing, payment, inventory, authentication and notification services.

This document maps every requirement of the final-project syllabus to concrete code, so each claim in the report can point to a file and a test.

---

## 1. Architecture

```mermaid
flowchart LR
    Browser -->|HTML forms + HttpOnly cookies| WEB[web/ routers]
    Client[Mobile / Postman / Swagger] -->|JSON + Bearer JWT| API[api/ routers]
    subgraph Gateway["Security middleware (Chain of Responsibility)"]
      IP[IpBlacklistCheck] --> RL[RateLimitCheck]
    end
    WEB & API --> Gateway
    Gateway --> SVC
    subgraph SVC["Service modules (future microservices)"]
      AUTH[Auth service]
      CAT[Catalog service]
      INV[Inventory service]
      ORD[Order service + CheckoutFacade]
      PAY[Payment service]
      NOTI[Notification service]
    end
    ORD -- publishes events --> BUS((EventBus))
    BUS --> INV & PAY & NOTI
    SVC --> REPO[repositories/] --> DB[(SQLite / PostgreSQL)]
    AUTH & Gateway --> REDIS[(Redis: token blacklist, IP blacklist, counters)]
```

**Layers:** `api/` + `web/` (presentation) → `services/` (business logic) → `repositories/` (data access) → `models/` (ORM entities). Cross-cutting pieces live in `core/` (config, DB, Redis, events, middleware, security) and `exceptions/`.

### Why a modular monolith rather than separate microservices (yet)

| | Modular monolith (chosen) | Microservices from day 1 |
|---|---|---|
| Deployment | 1 container + Redis | 6+ containers, gateway, broker, service discovery |
| Transactions | Checkout is ONE ACID transaction | Needs a Saga + compensating actions |
| Team size it fits | 1–5 developers | Several independent teams |
| Path to scale | Each `services/<module>` has its own repository, and modules talk through the `EventBus`. A module can be extracted by swapping the in-process bus for Redis Streams or RabbitMQ. | Already split |

The service boundaries (auth, catalog, inventory, orders, payments, notifications) are drawn as if the modules were separate services. They communicate through **events**, not direct calls: the order module never imports the notification module, and the bus connects them. This follows the "monolith first" advice, and the extraction path is explicit (see `core/events.py`, docstring "Microservice note").

---

## 2. Design patterns (GoF + enterprise)

| # | Pattern | Category | Where | Problem it solves | Proven by test |
|---|---|---|---|---|---|
| 1 | **Singleton** | Creational | `core/config.py` (`settings`), `core/redis.py` clients, `core/events.py` (`event_bus`) | One shared config, one connection pool, one event bus for the whole app | implicit in all tests |
| 2 | **Factory Method** | Creational | `services/payments/factory.py`, `services/notifications/channels.py` (`NotificationChannelFactory`), `core/redis.py` (`create_redis_client`) | Turn `"kaspi"` / `"sms"` into a fully assembled object; add new types without editing callers | `test_factory_builds_gateways_and_rejects_unknown` |
| 3 | **Builder** | Creational | `services/orders/builder.py` | An order has 10+ parts and derived totals that must be computed in order | `test_builder_computes_consistent_totals` |
| 4 | **Adapter** | Structural | `services/payments/adapters.py` | Kaspi SDK (tiyn, dicts) and card SDK (strings, exceptions) have incompatible interfaces | `test_kaspi_adapter_converts_tenge_to_tiyn` |
| 5 | **Decorator** | Structural | `services/payments/decorators.py` (`RetryingPaymentGateway`, `LoggingPaymentGateway`) | Add retry with exponential backoff and logging to *any* gateway without changing it; decorators stack | `test_retry_decorator_recovers_and_gives_up`, `test_transient_failures_are_retried` |
| 6 | **Facade** | Structural | `services/orders/checkout.py` (`CheckoutFacade`) | Checkout touches cart, inventory, pricing, payment, state machine and events; controllers call ONE method | `test_kaspi_checkout_pays_and_decrements_stock` |
| 7 | **Repository** | Enterprise | `repositories/` (`BaseRepository[T]` generic) | Services never write SQL; one place per model for queries | all service tests |
| 8 | **Strategy** | Behavioral | `services/pricing.py` (discount + shipping), `services/products.py` (sorting) | Many interchangeable pricing and sorting rules without if/elif chains | `test_discount_strategies_are_interchangeable` |
| 9 | **State** | Behavioral | `services/orders/states.py` | What can happen to an order depends on its status (e.g. you can't ship a cancelled order) | `test_state_allows_only_legal_transitions`, `test_customer_cannot_ship_but_staff_can_complete_flow` |
| 10 | **Observer** (Pub/Sub) | Behavioral | `core/events.py` + `services/event_handlers.py` | Cancel → restock + refund + notify, without the order code knowing any of them | `test_customer_cancel_restocks_refunds_and_notifies`, `test_event_bus_critical_vs_best_effort_handlers` |
| 11 | **Chain of Responsibility** | Behavioral | `core/middleware.py` (`IpBlacklistCheck → RateLimitCheck`) | Independent request checks that can be reordered, reused and tested alone | `test_security_chain_stops_at_first_failing_handler` |
| 12 | **Template Method** | Behavioral | `services/notifications/channels.py` (`NotificationChannel.send`) | All channels share the format → deliver → save → log skeleton; only the hooks differ | notifications appear after checkout |
| 13 | **Dependency Injection** | Enterprise | `core/dependencies.py` (`Depends`, `RoleChecker`) | Loose coupling; tests can swap Redis and gateways | `AuthService(token_blacklist=...)` |

### How the patterns cooperate in one request: "Place order"

1. **Chain of Responsibility** checks that the IP isn't banned and isn't over its rate limit.
2. **DI** builds `CheckoutFacade` with the request's DB session.
3. The **Facade** calls the **Builder**, which snapshots the cart and runs the discount and shipping **Strategies**.
4. `InventoryService` decrements stock atomically and publishes `LowStock` (**Observer**).
5. The **Factory** returns `Logging(Retrying(KaspiPayAdapter(KaspiPaySDK)))`, which is **Decorator** + **Adapter**.
6. The **State** machine moves PENDING → PAID and records history.
7. The facade commits and publishes `OrderPlaced`. **Observer** subscribers send notifications through **Template Method** channels.

---

## 3. Comparative analysis: why this pattern and not another?

| Decision | Chosen | Alternative | Why the choice |
|---|---|---|---|
| Payment providers | Adapter + Factory | if/elif per provider inside checkout | The if/elif chain grows with every provider, couples checkout to SDK details and violates Open/Closed |
| Retries | Decorator | Retry loop inside each adapter; inheritance `RetryingKaspiAdapter` | Copy-paste in every adapter; inheritance explodes (N providers × M behaviours), while decorators compose |
| Order lifecycle | State | `if order.status == ...` in each method | Rules end up spread across files; an illegal transition is easy to miss |
| Discounts | Strategy | Chain of Responsibility (try each rule) | Only ONE discount applies per order, so we *select* a strategy; a chain fits "several handlers may act" |
| Post-order reactions | Observer | Direct calls from `OrderService` | Direct calls create 4 dependencies and need edits for each new reaction |
| Security checks | Chain of Responsibility | One big middleware function | One function can't be reordered, reused or tested piece by piece |
| Notification channels | Template Method | Strategy | Channels share a fixed *skeleton* (save + log always happen); Template Method enforces that, Strategy wouldn't |
| Creating orders | Builder | Constructor with 10 args / Factory | Factory creates *variants*; Builder assembles *one complex object step by step* with validation |
| Token storage | Redis with TTL | DB table / in-process dict | O(1) lookups, automatic expiry, shared across workers (a Python dict isn't) |

---

## 4. SOLID in the code

| Principle | Example |
|---|---|
| **S**ingle Responsibility | `core/security.py` only does crypto; `AuthService` only does auth rules; `TokenRepository` only does SQL |
| **O**pen/Closed | New payment provider = new adapter + `PaymentGatewayFactory.register(...)`; no existing code changes |
| **L**iskov Substitution | `RetryingPaymentGateway`, `KaspiPayAdapter`, `CashOnDeliveryGateway` are all usable wherever a `PaymentGateway` is expected; fakeredis replaces Redis |
| **I**nterface Segregation | `PaymentGateway` has just `charge` + `refund`; `SecurityCheck` has just `check` |
| **D**ependency Inversion | Checkout depends on the `PaymentGateway` abstraction, not on SDKs; services raise domain exceptions, not HTTP ones |

---

## 5. Security features (beyond a basic JWT tutorial)

| Feature | Industry practice it follows | Where |
|---|---|---|
| Short-lived JWT access token (15–25 min, validated at startup) | OWASP JWT cheat sheet | `core/config.py`, `core/security.py` |
| Opaque refresh tokens, **SHA-256 hashed** in DB | A DB leak gives no usable tokens | `services/auth.py`, `models/tokens.py` |
| Refresh **rotation + reuse detection** (token families) | OAuth 2.0 Security BCP (RFC 9700) | `AuthService.refresh` |
| **Redis token blacklist** (jti), TTL = remaining lifetime | Immediate logout for stateless tokens | `services/blacklists.py` |
| Per-device sign-out (session `sid` blacklist) + "sign out everywhere" (`token_version`) | Session management | `AuthService.revoke_session / logout_everywhere` |
| **IP blacklist** in Redis + admin UI + auto-ban after 5 failed logins | Brute-force protection (OWASP ASVS V2) | `IpBlacklistService`, `/admin/security` |
| **Rate limiting** (stricter on `/auth`) with `Retry-After` | API abuse protection | `RateLimiter`, `RateLimitCheck` |
| Proxy-aware client IP (`TRUSTED_PROXIES`) | Prevents X-Forwarded-For spoofing | `resolve_client_ip` |
| Argon2id hashing + constant-time login (dummy hash) | OWASP Password Storage | `core/security.py` |
| `alg` pinned, issuer + required claims checked | Blocks `alg: none` & token confusion | `decode_access_token` |
| HttpOnly + SameSite=Lax cookies, refresh cookie path-scoped to `/auth` | XSS/CSRF mitigation | `core/web.py` |
| Atomic stock decrement (`UPDATE … WHERE stock >= q`) | Prevents overselling under concurrency | `ProductRepository.decrement_stock` |
| Security headers, `X-Request-ID`, `Cache-Control: no-store` | OWASP Secure Headers | `core/middleware.py` |
| IDOR protection, open-redirect protection | OWASP Top 10 A01 | `OrderRepository.get_for_user`, `safe_next` |
| Append-only **audit log** | Accountability / incident response | `AuditService`, `/admin/security` |

---

## 6. Refactoring log (for the "code refactoring and improvement tasks" requirement)

| # | Before (Lab 12 / v1 / summer project) | After (this version) | Benefit |
|---|---|---|---|
| 1 | Raw `sqlite3` SQL strings in repositories | SQLAlchemy 2.x ORM + generic `BaseRepository[T]` | Type-safe queries, CRUD written once, DB-agnostic (PostgreSQL ready) |
| 2 | Services raised `HTTPException` (summer project) | Domain exceptions + one global handler | Business layer reusable from CLI, tests and both web and API |
| 3 | Checkout loop in one service method | `CheckoutFacade` + `OrderBuilder` + `InventoryService` | Each step is testable alone; controllers stay thin |
| 4 | Order status was a free string | State pattern with explicit transitions + history table | Illegal transitions impossible; timeline for free |
| 5 | Notifications, restock and refund would be direct calls | `EventBus` + subscribers | New reaction = new subscriber, zero edits elsewhere |
| 6 | Access-token denylist in SQLite (v1) | Redis with TTL (summer project idea, now wired in) | O(1) check, self-cleaning, shared across workers |
| 7 | Refresh token in plain JWT (v1) | Opaque token, hashed, rotated, family reuse detection | Stolen-token detection; DB leak is harmless |
| 8 | IP ban only manual (summer project) | + auto-ban on brute force, + rate limiting, + proxy-aware IP | Real attack protection |
| 9 | Sorting via `if order_type == "desc"` | `ProductSortingStrategy` objects | Whitelisted, extensible, no SQL injection path |
| 10 | `datetime.utcnow()` scattered | `core/clock.utcnow()` | One source of time, easy to freeze in tests |

---

## 7. Mapping to the syllabus content requirements

| Requirement | Covered by |
|---|---|
| Fundamental design principles, terminology, classifications | §2 table (Creational / Structural / Behavioral), docstrings in each file |
| OOP principles, SOLID, encapsulation, abstraction, inheritance, polymorphism | §4; ABCs `PaymentGateway`, `OrderState`, `SecurityCheck`, `NotificationChannel`; polymorphic `charge()` / `check()` |
| Practical implementation of Creational, Structural, Behavioral patterns | §2: 3 creational, 3 structural, 5 behavioral |
| Analysis of real-world design cases | §3 comparative table; Kaspi vs card SDK adapter case |
| Comparative analysis of patterns and alternatives | §3; §1 monolith vs microservices |
| Identify and solve design problems | "Problem / Solution" block at the top of every pattern file |
| Code refactoring and improvement tasks | §6 |
| Practical solutions, justified decisions | §1, §5, tests (49) |

---

## 8. Defense demo script (≈ 8 minutes)

1. **(1 min) Problem.** E-commerce must handle orders, payments, stock, auth and notifications without turning into spaghetti.
2. **(1 min) Architecture.** Walk through the diagram in §1. Explain why it's a modular monolith with event-based boundaries.
3. **(3 min) Live demo as customer.** Add items, open checkout and apply `STUDENT10` (Strategy). Choose express delivery (Strategy) and pay with Kaspi (Factory + Adapter + Decorator). Show the order timeline (State) and the bell notification (Observer + Template Method).
4. **(1 min) Manager.** On the Orders board, click "Ship"; the buttons shown come from the State pattern.
5. **(1.5 min) Security as admin.** Show the session timer and the "Stay signed in" refresh (rotation). Block an IP on the Security page (Redis TTL) and show the audit log.
6. **(0.5 min) Quality.** Run `pytest -q`: 49 tests, one per pattern plus the full flows.
