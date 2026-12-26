# ElectroMarket 2.0 — Microservice-ready E-Commerce Platform

Final project for the Design Patterns / Software Architecture course (topic 1: *Microservices-Based E-Commerce Platform*). It is a Kaspi-style electronics marketplace built with **FastAPI · SQLAlchemy 2 · Redis · JWT**.

* **13 design patterns** in real use: Singleton, Factory Method, Builder, Adapter, Decorator, Facade, Repository, Strategy, State, Observer, Chain of Responsibility, Template Method, DI. See **[docs/PATTERNS.md](docs/PATTERNS.md)** for the full map, the comparative analysis, SOLID, the refactoring log and the defense script.
* **Security:** 15-min JWT access tokens, rotating hashed refresh tokens with reuse detection, a **Redis token blacklist**, a **Redis IP blacklist** with brute-force auto-ban, rate limiting and an audit log.
* **Order processing:** cart → checkout (promo codes, 3 delivery options, Kaspi / card / cash) → payment with automatic retries → order state machine → notifications.
* **49 automated tests**, including one unit test per pattern.

## Quick start

### Option A — local Python (no Docker, in-memory Redis)
```bash
uv sync                                               # creates .venv and installs deps from uv.lock
cp .env.sample .env                                   # optional; defaults work for local dev
uv run uvicorn main:app --reload
```

### Option B — Docker (real Redis)
```bash
docker compose up --build
```

Open http://127.0.0.1:8000 for the shop or http://127.0.0.1:8000/docs for Swagger (use the **Authorize** button there).

| Role | Email | Password | Can |
|---|---|---|---|
| Customer | customer@electromarket.kz | Customer12345! | shop, pay, cancel own orders |
| Manager | manager@electromarket.kz | Manager12345! | + products, ship/deliver orders |
| Admin | admin@electromarket.kz | Admin12345! | + IP blacklist, audit log |

Promo codes: `STUDENT10`, `WELCOME5000`, `IITU2026`. Carts with 3 or more items get −3% automatically.

Run the tests with `uv run pytest -q`.

## Project structure

```
main.py                  app factory: middleware, routers, startup (tables, seed, event wiring)
core/                    config (Singleton), database, redis (Factory), security (JWT/Argon2),
                         dependencies (DI + RoleChecker), middleware (Chain of Responsibility),
                         events (Observer), web (templates, cookies, flash), clock
models/                  SQLAlchemy entities: users, tokens, products, carts, orders, payments,
                         notifications, audit_logs
repositories/            Repository pattern: BaseRepository[T] + one per aggregate
schemas/                 Pydantic request/response models (validation)
services/
  auth.py                register / login / refresh rotation / revocation
  blacklists.py          Redis token blacklist, IP blacklist + auto-ban, rate limiter
  pricing.py             Strategy: discounts & shipping
  products.py            catalog + Strategy: sorting
  cart.py, inventory.py  cart rules, atomic stock reservation (+ LowStock event)
  orders/
    builder.py           Builder
    states.py            State
    checkout.py          Facade
    service.py           order queries & status changes
  payments/
    base.py              PaymentGateway interface
    providers.py         simulated Kaspi / card SDKs (incompatible on purpose)
    adapters.py          Adapter
    decorators.py        Decorator (retry with backoff, logging)
    factory.py           Factory Method
  notifications/
    channels.py          Template Method + Factory (in-app / email / SMS)
    service.py
  event_handlers.py      Observer subscribers (restock, refund, notify)
  audit.py               audit log
api/                     REST API (JSON, Bearer tokens)
web/                     website (HTML, HttpOnly cookies)
exceptions/              domain exceptions + global handlers
templates/, static/      Kaspi-style UI
scripts/seed.py          demo data
tests/                   auth, security, orders, patterns
```

## Key flows to try

1. **Brute force:** enter a wrong password 5 times. Your IP gets banned for 1 h and every page returns 403. As admin you can unblock it from another IP, or remove the key in `redis-cli -n 1`. In local mode without Redis, restart the app.
2. **Token blacklist:** log in via Swagger, call `/api/auth/logout`, then `/api/auth/me` with the same token. You get 401 with `reason: revoked`.
3. **Reuse detection:** call `/api/auth/refresh` twice with the same refresh token. The second call kills the whole session family.
4. **Payment retry:** set `KaspiPaySDK.fail_next_calls = 2` (see `tests/test_orders.py`). The order is still paid, after 3 attempts.
5. **State machine:** as manager, ship an order. It can't be cancelled after that (409).

## Video Demo
- https://youtu.be/Bqz1LQmYuDA
- **[ElectroMarket-demo.mp4](ElectroMarket-demo.mp4)**

## Inspecting Redis from the CLI

`redis-cli` only works with **real Redis** (Option B). In local mode (`REDIS_URL` empty) the app uses in-memory `fakeredis`, which lives inside the Python process, so use the admin API/UI instead. The compose file does not publish port 6379, so run the CLI inside the container:

```bash
docker compose exec redis redis-cli            # interactive shell (DB 0)
docker compose exec redis redis-cli -n 1 --scan --pattern "ip:*"   # one-off command against DB 1
```

Inside the shell, switch databases with `SELECT <n>`. The layout (from `core/redis.py`):

| DB | Holds | Key pattern | Value | TTL |
|---|---|---|---|---|
| 0 | revoked access tokens | `token:blacklist:<jti>` | `1` | until the token would have expired |
| 0 | revoked sessions (all tokens of one device) | `session:revoked:<sid>` | `1` | `ACCESS_TOKEN_EXPIRE_MINUTES` |
| 1 | banned IPs | `ip:<address>` | reason (`manual`, `auto: too many failed logins`) | ban length (`AUTO_BAN_HOURS`) |
| 2 | failed-login counters | `failed_logins:<ip>` | attempt count | `FAILED_LOGIN_WINDOW_SECONDS` |
| 2 | rate-limit buckets | `rate:<key>:<window>` | request count | window length |

Refresh tokens are **not** in Redis. They are hashed rows in the SQL database.

### Revoked tokens and sessions (DB 0)
```
SELECT 0
SCAN 0 MATCH token:blacklist:* COUNT 100   # revoked access tokens (repeat with the returned cursor until it is 0)
SCAN 0 MATCH session:revoked:* COUNT 100   # revoked sessions
EXISTS token:blacklist:<jti>               # 1 = revoked. Take the jti from the decoded JWT payload
TTL session:revoked:<sid>                  # seconds until the revocation entry disappears (-2 = no such key)
DBSIZE                                     # how many keys in this DB
```

### Blacklisted IPs (DB 1)
```
SELECT 1
SCAN 0 MATCH ip:* COUNT 100                # all banned IPs
GET ip:203.0.113.7                         # why it was banned
TTL ip:203.0.113.7                         # seconds until the ban lifts (-2 = not banned)
SETEX ip:203.0.113.7 3600 manual           # ban an IP for 1 h by hand
DEL ip:203.0.113.7                         # unban
```
Unbanning with `DEL` leaves the failed-login counter behind, so also run `-n 2 DEL failed_logins:<ip>`. The admin endpoint does both in one step.

### Brute-force counters and rate limits (DB 2)
```
SELECT 2
GET failed_logins:203.0.113.7              # failed attempts in the current window
TTL failed_logins:203.0.113.7
SCAN 0 MATCH rate:* COUNT 100              # live rate-limit buckets
```

### One-liners from the host
```bash
# list banned IPs with their remaining ban time
docker compose exec redis sh -c 'redis-cli -n 1 --scan --pattern "ip:*" | while read k; do echo "$k  $(redis-cli -n 1 GET $k)  ttl=$(redis-cli -n 1 TTL $k)s"; done'

# count revoked tokens
docker compose exec redis sh -c 'redis-cli -n 0 --scan --pattern "token:blacklist:*" | wc -l'

# watch commands as the app issues them (Ctrl+C to stop). Handy during the demo
docker compose exec redis redis-cli MONITOR
```
Prefer `SCAN` / `--scan` over `KEYS` outside of a toy database: `KEYS` blocks Redis while it walks every key (the app itself uses `scan_iter` for the same reason).

## Configuration

All settings live in `.env` (see `.env.sample`). The important ones are `SECRET_KEY` (≥ 32 chars), `ACCESS_TOKEN_EXPIRE_MINUTES` (must be 15–25), `REDIS_URL`, `TRUSTED_PROXIES`, `MAX_FAILED_LOGINS` and the rate limits.

## Known limitations (honest scope)

* Payment providers and e-mail/SMS are **simulated**; the adapters show where the real SDK calls go.
* There is no CSRF token; SameSite=Lax cookies cover the main CSRF vector for form posts.
* The database schema is created with `create_all`. Production would use Alembic migrations and PostgreSQL.
* The event bus is in-process. See `core/events.py` for the path to Redis Streams or RabbitMQ.
