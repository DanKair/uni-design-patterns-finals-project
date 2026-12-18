# Security

How ElectroMarket authenticates users, revokes sessions, and defends against abuse.

---

## 1. Files at a glance

| File | Role |
|---|---|
| `core/security.py` | Pure helpers: password hashing, JWT create/decode, refresh-token generation and hashing. No DB, no Redis |
| `services/auth.py` | `AuthService`: register, login, verify, refresh, logout, sessions |
| `models/tokens.py` | `RefreshToken` table |
| `services/blacklists.py` | Redis-backed `TokenBlacklistService`, `IpBlacklistService`, `RateLimiter` |
| `core/redis.py` | Redis connections (real Redis, or an in-memory fake when `REDIS_URL` is empty) |
| `core/middleware.py` | Per-request security: client IP, **Chain of Responsibility** checks, security headers |
| `core/dependencies.py` | `get_current_user`, `RoleChecker`, and the `CurrentUser / StaffUser / AdminUser` shortcuts |
| `services/audit.py` + `models/audit_logs.py` | Append-only journal of security events |
| `exceptions/handlers.py` | Turns `AuthError`, 429 etc. into JSON (API) or redirects (browser) |
| `core/config.py` | All limits (token lifetimes, ban times, rate limits) |

---

## 2. Roles

`UserRole` in `models/users.py`:

| Role | Can |
|---|---|
| `customer` | Browse, cart, order, cancel own order |
| `manager` | Everything above + manage products, move orders through fulfilment |
| `admin` | Everything above + security (IP bans, audit log) |

Enforced by `RoleChecker` in `core/dependencies.py`:

```python
StaffUser   # manager or admin  (require_staff)
AdminUser   # admin only        (require_admin)
```

Put `StaffUser` or `AdminUser` as a route parameter and FastAPI returns 403 for anyone else. The server re-reads the role from the DB. It never trusts the `role` claim inside the token.

---

## 3. Passwords (`core/security.py`)

- Hashed with **Argon2id** (`pwdlib`, recommended settings). It is slow and memory-hard on purpose.
- **Timing-attack defense:** if the e-mail doesn't exist, `authenticate()` still verifies against `DUMMY_PASSWORD_HASH`, so "unknown e-mail" and "wrong password" take the same time. The error message is also identical ("Invalid email or password"). This stops attackers from discovering which e-mails are registered.

---

## 4. Tokens

Two tokens, two jobs.

| | Access token | Refresh token |
|---|---|---|
| Format | **JWT** (signed) | **Opaque random string** (256-bit) |
| Lifetime | 15 min (config allows 15 to 25) | 7 days |
| Sent | Every request (`Authorization: Bearer` or `access_token` cookie) | Only to get a new access token |
| Stored on server | **No** (stateless) | **Yes**, as a SHA-256 **hash** in `refresh_tokens` |

**Why store only the hash?** If the database leaks, the attacker gets hashes and cannot use them as tokens.

**JWT claims:**

| Claim | Meaning |
|---|---|
| `sub` | User id |
| `role` | UI hint only |
| `ver` | The user's `token_version` (for "log out everywhere") |
| `sid` | Session id = `jti` of the matching refresh token |
| `jti` | Unique id of this token (so it can be blacklisted) |
| `type` | Must be `"access"` |
| `iss`, `iat`, `exp` | Issuer, issued-at, expiry |

`decode_access_token` pins the algorithm list (blocks the `alg: none` attack), checks the issuer, requires the claims above, and checks `type == "access"`.

**Browser vs. API:** `extract_access_token` prefers the `Authorization: Bearer` header (API clients, Swagger) and falls back to the cookie (browser).

---

## 5. Login and verification flows

### Login (`AuthService.login`)

```
1. find user by lowercase e-mail
2. verify password (dummy hash if no such user)
3. on failure → count failure for this IP → auto-ban after 5 → audit → AuthError
4. on success → clear failure counter → issue tokens → audit
```

`issue_tokens` creates a `RefreshToken` row (with a new `family_id`) and a matching access token. It also deletes expired refresh tokens as cheap housekeeping.

### Every protected request (`AuthService.verify_access_token`)

Checks run cheapest first:

1. **JWT** signature, expiry, issuer, type.
2. **Redis blacklist**: is this `jti` or `sid` revoked?
3. **DB**: does the user exist and is `is_active` true?
4. **Token version**: does `ver` match `user.token_version`?

Any failure raises `AuthError` with a `reason` (`expired`, `revoked`, `invalid`, ...). The exception handler turns it into a 401 JSON for `/api/*`, or a redirect to the login page for browsers.

---

## 6. Revoking access

JWTs can't be "deleted", so there are four layers:

| Layer | How | Use |
|---|---|---|
| **Expiry** | `exp` claim | Default. Token dies by itself in 15 min |
| **Token blacklist** | Redis key `token:blacklist:{jti}` with TTL = remaining lifetime | Logout on this device |
| **Session revoke** | Redis key `session:revoked:{sid}` | Sign out *one other* device |
| **Token version** | `users.token_version += 1` | "Log out everywhere", password change |

Redis keys always have a TTL, so a blacklisted token only stays in Redis until it would have expired anyway and Redis cleans itself up.

| Action | Method |
|---|---|
| Logout this device | `logout()`: blacklist the `jti`, revoke the refresh token |
| Logout everywhere | `logout_everywhere()`: bump `token_version`, revoke all refresh tokens |
| Sign out one device | `revoke_session()` (from the "Active sessions" page) |
| Change password | `change_password()`: bump version, revoke all, issue **new** tokens for this device |

---

## 7. Refresh-token rotation and theft detection

`AuthService.refresh()`:

```
1. hash the presented token, find its DB row
2. row already REVOKED?  → REUSE DETECTED
       revoke the whole family, bump token_version, audit "security.refresh_token_reuse"
3. expired? → reject
4. otherwise ROTATE: create a new token in the same family, revoke the old one (one transaction)
```

**Why:** every refresh invalidates the old refresh token. If a *revoked* one shows up again, either the user or an attacker is replaying a stolen copy. We can't tell which, so the whole `family_id` (the login chain) is killed and the user must sign in again.

The revoke uses a **conditional UPDATE**, so two parallel refreshes can't both succeed.

---

## 8. Request-level defenses (`core/middleware.py`)

`security_middleware` runs on every request:

1. **Resolve client IP** (`resolve_client_ip`). `X-Forwarded-For` is only trusted if the direct peer is in `TRUSTED_PROXIES`, since anyone can fake that header.
2. Assign an **`X-Request-ID`** (also returned in the response, for matching logs to user reports).
3. Run the **security chain** (skipped for `/static`).
4. After the response: add security headers.

### Chain of Responsibility

```
 IpBlacklistCheck ──▶ RateLimitCheck ──▶ (endpoint)
   403 if banned         429 if too many
```

Each check either **stops** the request by returning a response, or passes it on. Adding a check = one new `SecurityCheck` subclass + one line in `build_security_chain()`.

| Check | Rule | Config |
|---|---|---|
| `IpBlacklistCheck` | IP is in Redis (`ip:{ip}`) → 403 | |
| `RateLimitCheck` | 120 req/min per IP in general, **20/min** on `/auth` and `/api/auth` → 429 + `Retry-After` | `RATE_LIMIT_PER_MINUTE`, `AUTH_RATE_LIMIT_PER_MINUTE` |

`RateLimiter` is a fixed-window counter: Redis key `rate:{group}:{ip}:{minute-bucket}`, `INCR` + `EXPIRE` in one pipeline.

### Brute-force auto-ban (`IpBlacklistService.register_failed_login`)

- Each failed login increments `failed_logins:{ip}` (the window starts at the first failure).
- At `MAX_FAILED_LOGINS` (5) the IP is blocked for `AUTO_BAN_HOURS` (1 h) via a key with a TTL, so the ban lifts itself.
- A successful login clears the counter.
- Admins can list, block and unblock IPs at `/admin/security` or `/api/admin/...`.

### Response headers

`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` (pages contain personal data), `Server-Timing`.

---

## 9. Other protections

| Threat | Defense | Where |
|---|---|---|
| SQL injection | SQLAlchemy bound parameters. User sort input only *selects* a strategy and never reaches SQL text | repositories, `SORT_STRATEGIES` |
| IDOR (opening other users' orders) | Queries filter by owner | `OrderRepository.get_for_user` |
| XSS stealing tokens | `HttpOnly` cookies | `core/web.py` |
| CSRF | `SameSite=Lax` cookies, and the refresh cookie is scoped to the `/auth` path | `core/web.py` |
| Open redirect after login | `safe_next()` only allows same-site paths | `core/web.py` |
| User enumeration | Same error message and same timing for unknown e-mail vs. wrong password | `AuthService.authenticate` |
| Stolen DB | Password hashes (Argon2id) and refresh-token hashes (SHA-256), never plaintext | |

---

## 10. Audit log

Every security-relevant event is written to `audit_logs`: who, which IP, what, plus a JSON blob of details. An admin reads it through `GET /api/admin/audit-log`.

| Event name | When |
|---|---|
| `user.registered` | Sign-up |
| `auth.login`, `auth.login_failed` | Login result |
| `security.ip_auto_banned`, `security.ip_blocked`, `security.ip_unblocked` | Ban events |
| `security.refresh_token_reuse` | Possible token theft |
| `auth.logout`, `auth.logout_all`, `auth.session_revoked`, `auth.password_changed` | Session changes |
| `order.placed`, `order.status_changed`, `payment.failed` | Business events |

`AuditService.log(..., commit=True)` commits immediately by default. Pass `commit=False` if you are inside a larger transaction.

---

## 11. Redis layout

| DB | Purpose | Key examples |
|---|---|---|
| 0 | Token blacklist | `token:blacklist:{jti}`, `session:revoked:{sid}` |
| 1 | IP blacklist | `ip:{ip}` (value = reason) |
| 2 | Counters | `failed_logins:{ip}`, `rate:{group}:{ip}:{bucket}` |

With `REDIS_URL` empty, an **in-memory fake Redis** is used (handy locally and in tests). The data is lost on restart. If you ban yourself locally, restart the app.

---

## 12. Quick reference: "I want to..."

| Task | Where |
|---|---|
| Protect a route for logged-in users | Add `current: CurrentUser` to the route |
| Protect a route for staff or admin | `StaffUser` / `AdminUser` |
| Change token lifetimes or ban rules | `core/config.py` |
| Add a request check (e.g. geo-block) | New `SecurityCheck` subclass + `build_security_chain()` |
| Log a new security event | `audit.log("my.event", user_id=..., ip=..., **details)` |
| See why a request got 401 | The `reason` field in the JSON (`missing`, `invalid`, `expired`, `revoked`, `reuse`, `credentials`) |
