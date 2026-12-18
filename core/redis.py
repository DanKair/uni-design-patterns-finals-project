"""
Redis connections (same layout as the summer project):

    DB 0 -> token blacklist   (revoked access-token JTIs)
    DB 1 -> IP blacklist      (banned IPs)
    DB 2 -> counters          (rate limits, failed logins)

PATTERN: Factory Method + Singleton
    `create_redis_client()` decides WHICH implementation to build:
      * real Redis if REDIS_URL is set (production / docker-compose)
      * fakeredis (in-memory, same API) otherwise (local dev / tests)
    The rest of the code never knows which one it got — both expose the same
    methods (`setex`, `exists`, `incr`, ...), so they are interchangeable
    (Liskov Substitution Principle). The clients are created once at import.
"""
import redis

from .config import settings

# One shared in-memory server so the three fake "databases" behave like one Redis instance
_fake_server = None


def create_redis_client(db: int) -> redis.Redis:
    global _fake_server

    if settings.REDIS_URL:
        return redis.Redis.from_url(settings.REDIS_URL, db=db, decode_responses=True)

    import fakeredis  # imported lazily: not needed when real Redis is used
    if _fake_server is None:
        _fake_server = fakeredis.FakeServer()
    return fakeredis.FakeRedis(server=_fake_server, db=db, decode_responses=True)

# Connection to DB 0 (Token Blacklist)
token_blacklist = create_redis_client(db=0)

# Connection to DB 1 (Blocked IPs)
ip_redis = create_redis_client(db=1)

# Connection to DB 2 (Counters: rate limiting, failed logins)
counters_redis = create_redis_client(db=2)
