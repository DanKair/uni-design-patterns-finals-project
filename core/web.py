"""
View helpers for the server-rendered website: Jinja2 setup, flash messages,
auth cookies, and the per-request `Page` object every HTML router uses.
"""
import json
import time
from dataclasses import dataclass
from typing import Annotated, Optional
from urllib.parse import quote, unquote

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from core.config import settings
from core.dependencies import (ACCESS_COOKIE, REFRESH_COOKIE, CartSvc, NotificationSvc,
                               OptionalUser, ProductSvc)
from exceptions.domain import AuthError, ForbiddenError
from services.auth import AuthenticatedUser, TokenPair

templates = Jinja2Templates(directory="templates")


def money(value) -> str:
    """1234567 -> '1 234 567 ₸' (narrow no-break spaces, Kazakh style)."""
    if value is None:
        return ""
    sign = "−" if int(value) < 0 else ""
    return sign + f"{abs(int(value)):,}".replace(",", "\u202f") + "\u00a0₸"


templates.env.filters["money"] = money
templates.env.globals.update(
    app_name=settings.APP_NAME,
    access_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
    max_failed_logins=settings.MAX_FAILED_LOGINS,
    auto_ban_hours=settings.AUTO_BAN_HOURS,
    now_ts=lambda: int(time.time()),
)


# ---------------------------------------------------------------- auth cookies
def set_auth_cookies(response, pair: TokenPair) -> None:
    now = int(time.time())
    common = dict(
        httponly=True,                 # JS can't read it -> an XSS bug can't steal it
        secure=settings.HTTPS_ENABLED, # only sent over HTTPS in production
        samesite="lax",                # not sent on cross-site POST -> CSRF mitigation
    )
    response.set_cookie(ACCESS_COOKIE, pair.access_token, max_age=pair.access_expires_at - now,
                        path="/", **common)
    # The refresh cookie is ONLY sent to /auth/* — it never travels with normal page requests
    response.set_cookie(REFRESH_COOKIE, pair.refresh_token, max_age=pair.refresh_expires_at - now,
                        path="/auth", **common)


def clear_auth_cookies(response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/auth")


# ---------------------------------------------------------------- flash messages
FLASH_COOKIE = "flash"


def redirect(url: str, message: Optional[str] = None, category: str = "success") -> RedirectResponse:
    """303 See Other -> browser follows with GET (Post/Redirect/Get pattern: no double submits on F5)."""
    response = RedirectResponse(url, status_code=303)
    if message:
        response.set_cookie(FLASH_COOKIE, quote(json.dumps([category, message])),
                            max_age=30, httponly=True, samesite="lax")
    return response


def _pop_flash(request: Request) -> Optional[tuple[str, str]]:
    raw = request.cookies.get(FLASH_COOKIE)
    if not raw:
        return None
    try:
        category, message = json.loads(unquote(raw))
        return str(category), str(message)
    except (ValueError, TypeError):
        return None


def safe_next(url: Optional[str], default: str = "/") -> str:
    """Only local redirects: blocks open-redirect attacks like ?next=https://evil.com"""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return default


# ---------------------------------------------------------------- per-request page context
@dataclass
class Page:
    request: Request
    current: Optional[AuthenticatedUser]
    categories: list
    cart_count: int
    unread_count: int

    @property
    def user(self):
        return self.current.user if self.current else None

    def render(self, template: str, status_code: int = 200, **context):
        flash = _pop_flash(self.request)
        auth_error = getattr(self.request.state, "auth_error", None)
        if not flash and auth_error == "expired":
            flash = ("info", "Your session has expired. Please sign in again.")
        response = templates.TemplateResponse(
            self.request, template,
            {
                "user": self.user,
                "session_expires_at": self.current.expires_at if self.current else None,
                "categories": self.categories,
                "cart_count": self.cart_count,
                "unread_count": self.unread_count,
                "flash": flash,
                **context,
            },
            status_code=status_code,
        )
        if self.request.cookies.get(FLASH_COOKIE):
            response.delete_cookie(FLASH_COOKIE)
        if auth_error:
            response.delete_cookie(ACCESS_COOKIE, path="/")  # drop the dead token
        return response


def get_page(request: Request, current: OptionalUser, products: ProductSvc,
             carts: CartSvc, notifications: NotificationSvc) -> Page:
    user_id = current.user.id if current else None
    return Page(
        request, current, products.list_categories(),
        cart_count=carts.count(user_id) if user_id else 0,
        unread_count=notifications.unread_count(user_id) if user_id else 0,
    )


PageCtx = Annotated[Page, Depends(get_page)]


def get_auth_page(page: PageCtx) -> Page:
    if page.current is None:
        reason = getattr(page.request.state, "auth_error", None) or "missing"
        raise AuthError("Please sign in to continue.", reason=reason)
    return page


def get_staff_page(page: Annotated[Page, Depends(get_auth_page)]) -> Page:
    if not page.user.is_staff:
        raise ForbiddenError("Staff access required.")
    return page


def get_admin_page(page: Annotated[Page, Depends(get_auth_page)]) -> Page:
    if not page.user.is_admin:
        raise ForbiddenError("Administrator access required.")
    return page


AuthPage = Annotated[Page, Depends(get_auth_page)]
StaffPage = Annotated[Page, Depends(get_staff_page)]
AdminPage = Annotated[Page, Depends(get_admin_page)]
