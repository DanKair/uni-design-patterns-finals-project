"""
HTTP middleware: client-IP resolution, security checks, request id, security headers.

PATTERN: Chain of Responsibility (Behavioral)

Problem: before a request reaches any endpoint it must pass several independent
checks (is the IP banned? is it sending too many requests? ...). Hard-coding
them as one long function makes it impossible to reorder, reuse or test them
separately, and adding a new check means editing that function.

Solution: each check is a handler object with `handle(request)`. A handler either
STOPS the request (returns a Response) or passes it to the NEXT handler.
The chain is assembled in one place:   IpBlacklistCheck -> RateLimitCheck
Adding e.g. a GeoBlockCheck = one new class + one line in `build_security_chain()`.
"""
import ipaddress
import time
import uuid
from abc import ABC, abstractmethod
from typing import Optional

from fastapi import Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

from core.config import settings
from services.blacklists import IpBlacklistService, RateLimiter


# ---------------------------------------------------------------- client IP
def resolve_client_ip(request: Request) -> str:
    """
    Behind a reverse proxy (nginx) every request comes FROM the proxy's IP, and the
    real client IP is in X-Forwarded-For. But that header can be faked by anyone, so
    we only trust it when the direct peer is one of our TRUSTED_PROXIES.
    """
    peer = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and peer in settings.trusted_proxies:
        # Walk from the right: the first address that is NOT our proxy is the client
        for candidate in reversed([ip.strip() for ip in forwarded.split(",")]):
            if candidate not in settings.trusted_proxies:
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    break
    return peer


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api/") or "application/json" in request.headers.get("accept", "")


# ---------------------------------------------------------------- chain handlers
class SecurityCheck(ABC):
    def __init__(self):
        self._next: Optional[SecurityCheck] = None

    def set_next(self, handler: "SecurityCheck") -> "SecurityCheck":
        self._next = handler
        return handler  # allows a.set_next(b).set_next(c)

    def handle(self, request: Request) -> Optional[Response]:
        response = self.check(request)
        if response is not None:
            return response             # stop the chain
        if self._next:
            return self._next.handle(request)
        return None                     # every check passed

    @abstractmethod
    def check(self, request: Request) -> Optional[Response]:
        ...


class IpBlacklistCheck(SecurityCheck):
    def __init__(self, service: IpBlacklistService):
        super().__init__()
        self.service = service

    def check(self, request):
        if not self.service.is_blocked(request.state.client_ip):
            return None
        message = "Access denied: your IP address is blocked."
        if _wants_json(request):
            return JSONResponse({"detail": message}, status_code=403)
        return HTMLResponse(
            "<!doctype html><title>403</title><body style='font-family:system-ui;text-align:center;padding:80px'>"
            f"<h1 style='color:#f14635'>403</h1><p>{message}</p><p style='color:#888'>IP: {request.state.client_ip}</p>",
            status_code=403)


class RateLimitCheck(SecurityCheck):
    def __init__(self, limiter: RateLimiter):
        super().__init__()
        self.limiter = limiter

    def check(self, request):
        path = request.url.path
        is_auth = path.startswith(("/auth/", "/api/auth/"))
        limit = settings.AUTH_RATE_LIMIT_PER_MINUTE if is_auth else settings.RATE_LIMIT_PER_MINUTE
        group = "auth" if is_auth else "general"

        retry_after = self.limiter.hit(f"{group}:{request.state.client_ip}", limit, window=60)
        if retry_after is None:
            return None
        return JSONResponse({"detail": "Too many requests. Slow down.", "retry_after": retry_after},
                            status_code=429, headers={"Retry-After": str(retry_after)})


def build_security_chain() -> SecurityCheck:
    chain = IpBlacklistCheck(IpBlacklistService())
    chain.set_next(RateLimitCheck(RateLimiter()))
    return chain


# ---------------------------------------------------------------- the middleware itself
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",          # no MIME sniffing
    "X-Frame-Options": "DENY",                     # no clickjacking via <iframe>
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


async def security_middleware(request: Request, call_next):
    """Runs for EVERY request (static files only get the IP check skipped for speed)."""
    started = time.perf_counter()
    request.state.client_ip = resolve_client_ip(request)
    request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]

    if not request.url.path.startswith("/static"):
        blocked = request.app.state.security_chain.handle(request)
        if blocked is not None:
            blocked.headers["X-Request-ID"] = request.state.request_id
            return blocked

    response = await call_next(request)

    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    if not request.url.path.startswith("/static"):
        response.headers.setdefault("Cache-Control", "no-store")  # pages contain personal data
    response.headers["X-Request-ID"] = request.state.request_id   # correlate logs <-> user reports
    response.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - started) * 1000:.1f}"
    return response
