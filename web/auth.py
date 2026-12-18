"""
Auth pages for the browser. Same AuthService as the REST API, but tokens live in
HttpOnly cookies instead of the JSON body.
"""
import time

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError

from core.dependencies import ACCESS_COOKIE, REFRESH_COOKIE, AuthSvc, Client
from core.web import AuthPage, PageCtx, clear_auth_cookies, redirect, safe_next, set_auth_cookies
from exceptions.domain import AppError, AuthError
from schemas.auth import ChangePasswordRequest, UserCreate

router = APIRouter(prefix="/auth", tags=["Web · Auth"], include_in_schema=False)

REASON_MESSAGES = {
    "expired": "Your session has expired (the access token lifetime is over). Please sign in again.",
    "revoked": "This session was signed out.",
    "reuse": "For your security we ended all sessions. Please sign in again.",
}


def _first_error(error: PydanticValidationError) -> str:
    """Turns Pydantic's error list into one human sentence for the form."""
    first = error.errors()[0]
    return str(first.get("msg", "Invalid input")).removeprefix("Value error, ")


@router.get("/login")
def login_form(page: PageCtx, auth: AuthSvc, next: str = "/", reason: str = ""):
    if page.user:
        return redirect(safe_next(next))
    # Access token gone but refresh cookie still valid? Offer one-click "Continue as …"
    returning = auth.peek_refresh_user(page.request.cookies.get(REFRESH_COOKIE))
    return page.render("auth/login.html", next=safe_next(next), returning=returning,
                       notice=REASON_MESSAGES.get(reason))


@router.post("/login")
def login(page: PageCtx, auth: AuthSvc, client: Client,
          email: str = Form(""), password: str = Form(""), next: str = Form("/")):
    try:
        user, pair = auth.login(email, password, client)
    except AuthError as error:
        attempts = auth.ip_blacklist.failed_attempts(client.ip)
        return page.render("auth/login.html", status_code=401, error=error.message, email=email,
                           next=safe_next(next), returning=None, attempts=attempts)
    response = redirect(safe_next(next), f"Welcome back, {user.first_name}!")
    set_auth_cookies(response, pair)
    return response


@router.get("/register")
def register_form(page: PageCtx):
    if page.user:
        return redirect("/")
    return page.render("auth/register.html")


@router.post("/register")
def register(page: PageCtx, auth: AuthSvc, client: Client,
             full_name: str = Form(""), email: str = Form(""),
             password: str = Form(""), confirm: str = Form("")):
    try:
        data = UserCreate(email=email, full_name=full_name, password=password, password_confirm=confirm)
        user = auth.register(email=data.email, full_name=data.full_name, password=data.password, client=client)
    except PydanticValidationError as error:
        return page.render("auth/register.html", status_code=422, error=_first_error(error),
                           full_name=full_name, email=email)
    except AppError as error:
        return page.render("auth/register.html", status_code=error.status_code, error=error.message,
                           full_name=full_name, email=email)
    response = redirect("/", f"Account created. Welcome, {user.first_name}!")
    set_auth_cookies(response, auth.issue_tokens(user, client))
    return response


@router.post("/refresh")
def refresh(request: Request, auth: AuthSvc, client: Client, next: str = Form("/")):
    """
    Called by the session timer (fetch -> JSON) or the 'Continue as …' button (form post).
    Rotates the refresh token and issues a fresh access token.
    """
    wants_json = "application/json" in request.headers.get("accept", "")
    try:
        user, pair = auth.refresh(request.cookies.get(REFRESH_COOKIE), client)
    except AuthError as error:
        response = (JSONResponse({"detail": error.message, "reason": error.reason}, status_code=401)
                    if wants_json else redirect(f"/auth/login?reason={error.reason}"))
        clear_auth_cookies(response)
        return response

    response = (JSONResponse({"access_expires_at": pair.access_expires_at, "server_time": int(time.time())})
                if wants_json else redirect(safe_next(next), f"Session restored. Welcome back, {user.first_name}!"))
    set_auth_cookies(response, pair)
    return response


@router.post("/logout")
def logout(request: Request, auth: AuthSvc, client: Client):
    auth.logout(request.cookies.get(ACCESS_COOKIE), request.cookies.get(REFRESH_COOKIE), client)
    response = redirect("/", "You have been signed out.", "info")
    clear_auth_cookies(response)
    return response


@router.post("/logout-all")
def logout_all(page: AuthPage, auth: AuthSvc, client: Client):
    auth.logout_everywhere(page.user, client)
    response = redirect("/auth/login", "Signed out on all devices.", "info")
    clear_auth_cookies(response)
    return response


@router.get("/account")
def account(page: AuthPage, auth: AuthSvc):
    return page.render("auth/account.html", sessions=auth.active_sessions(page.user.id),
                       current_session=page.current.session_id, token_jti=page.current.jti)


@router.post("/sessions/{session_id}/revoke")
def revoke_session(session_id: str, page: AuthPage, auth: AuthSvc, client: Client):
    auth.revoke_session(page.user, session_id, client)
    return redirect("/auth/account", "Device signed out.", "info")


@router.post("/change-password")
def change_password(page: AuthPage, auth: AuthSvc, client: Client,
                    current_password: str = Form(""), new_password: str = Form(""), confirm: str = Form("")):
    try:
        data = ChangePasswordRequest(current_password=current_password, new_password=new_password,
                                     password_confirm=confirm)
        pair = auth.change_password(page.user, data.current_password, data.new_password, client)
    except PydanticValidationError as error:
        return redirect("/auth/account", _first_error(error), "error")
    except AuthError as error:
        return redirect("/auth/account", error.message, "error")
    response = redirect("/auth/account", "Password changed. Other devices were signed out.")
    set_auth_cookies(response, pair)
    return response
