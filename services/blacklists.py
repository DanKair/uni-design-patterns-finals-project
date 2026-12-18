"""
Redis-backed blacklists and counters.

    TokenBlacklistService  - revoked access tokens / sessions   (Redis DB 0)
    IpBlacklistService     - banned IPs + brute-force auto-ban  (Redis DB 1 + DB 2)
    RateLimiter            - requests per IP per minute         (Redis DB 2)

Every Redis key gets a TTL, so Redis cleans itself up: a blacklisted token only
needs to stay blacklisted until the moment it would have expired anyway.
"""
import time
from dataclasses import dataclass
from typing import Optional

import redis

from core.config import settings
from core.redis import counters_redis, ip_redis, token_blacklist


class TokenBlacklistService:
    """Access tokens are stateless, so revoking one = remembering its id until it expires."""

    def __init__(self, store: redis.Redis = token_blacklist):
        self.store = store  # injected -> tests can pass any Redis-like object

    def blacklist_token(self, jti: str, expires_at: int) -> None:
        ttl = expires_at - int(time.time())
        if ttl > 0:  # already expired tokens don't need blacklisting
            # setex sets the key, expiration time (TTL), and value simultaneously
            self.store.setex(f"token:blacklist:{jti}", ttl, "1")

    def revoke_session(self, session_id: str) -> None:
        """Kills every access token of ONE device (they all share the same `sid`)."""
        ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        self.store.setex(f"session:revoked:{session_id}", ttl, "1")

    def is_revoked(self, jti: str, session_id: str) -> bool:
        # One round-trip for both checks: O(1) lookups
        return self.store.exists(f"token:blacklist:{jti}", f"session:revoked:{session_id}") > 0


@dataclass
class BlockedIp:
    ip: str
    reason: str
    expires_in_seconds: int


class IpBlacklistService:
    def __init__(self, store: redis.Redis = ip_redis, counters: redis.Redis = counters_redis):
        self.store = store
        self.counters = counters

    def is_blocked(self, ip: str) -> bool:
        return bool(self.store.exists(f"ip:{ip}"))

    def block(self, ip: str, hours: int, reason: str = "manual") -> None:
        # TTL in seconds -> the ban lifts itself automatically
        self.store.setex(f"ip:{ip}", hours * 3600, reason)

    def unblock(self, ip: str) -> bool:
        self.counters.delete(f"failed_logins:{ip}")
        return self.store.delete(f"ip:{ip}") == 1

    def list_blocked(self) -> list[BlockedIp]:
        result = []
        # scan_iter instead of KEYS: KEYS blocks Redis on big databases
        for key in self.store.scan_iter("ip:*"):
            reason = self.store.get(key)
            ttl = self.store.ttl(key)
            if reason is not None:
                result.append(BlockedIp(key.removeprefix("ip:"), reason, max(ttl, 0)))
        return sorted(result, key=lambda b: b.ip)

    # ---- brute-force protection ----------------------------------------------
    def register_failed_login(self, ip: str) -> bool:
        """
        Algorithm FLOW:
        1. Increment the failed-login counter of this IP.
        2. On the first failure start the time window (EXPIRE).
        3. If the counter reaches MAX_FAILED_LOGINS -> ban the IP automatically.
        Returns True if the IP has just been banned.
        """
        key = f"failed_logins:{ip}"
        failures = self.counters.incr(key)
        if failures == 1:
            self.counters.expire(key, settings.FAILED_LOGIN_WINDOW_SECONDS)

        if failures >= settings.MAX_FAILED_LOGINS:
            self.block(ip, settings.AUTO_BAN_HOURS, reason="auto: too many failed logins")
            self.counters.delete(key)
            return True
        return False

    def failed_attempts(self, ip: str) -> int:
        return int(self.counters.get(f"failed_logins:{ip}") or 0)

    def clear_failed_logins(self, ip: str) -> None:
        self.counters.delete(f"failed_logins:{ip}")


class RateLimiter:
    """
    Fixed-window rate limiter: at most `limit` requests per `window` seconds per key.
    Simple, O(1), and good enough for an API gateway in front of a shop.
    """

    def __init__(self, store: redis.Redis = counters_redis):
        self.store = store

    def hit(self, key: str, limit: int, window: int = 60) -> Optional[int]:
        """Counts one request. Returns None if allowed, otherwise seconds until the window resets."""
        bucket = f"rate:{key}:{int(time.time() // window)}"
        # pipeline = send both commands in one network round-trip
        pipe = self.store.pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, window)
        count, _ = pipe.execute()

        if count > limit:
            return window - int(time.time() % window)
        return None
