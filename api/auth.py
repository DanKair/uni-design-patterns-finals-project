"""
REST auth API. Tokens travel in the JSON body + `Authorization: Bearer <token>`.
(The website uses the same AuthService but keeps tokens in HttpOnly cookies — see web/auth.py.)
Try it at /docs -> "Authorize".
"""
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from core.dependencies import AuthSvc, Client, CurrentUser, extract_access_token
from schemas.auth import (ChangePasswordRequest, LogoutRequest, RefreshRequest, SessionResponse,
                          TokenPairsResponse, UserCreate)
from schemas.users import UserResponse
from services.auth import TokenPair

router = APIRouter(prefix="/api/auth", tags=["API · Auth"])


def _token_response(pair: TokenPair) -> TokenPairsResponse:
    return TokenPairsResponse(access_token=pair.access_token, refresh_token=pair.refresh_token,
                              expires_in=pair.access_expires_at - int(time.time()))


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def api_register(user: UserCreate, auth: AuthSvc, client: Client):
    return auth.register(email=user.email, full_name=user.full_name, password=user.password, client=client)


@router.post("/login", response_model=TokenPairsResponse)
def api_login(form: Annotated[OAuth2PasswordRequestForm, Depends()], auth: AuthSvc, client: Client):
    """
    OAuth2 password flow: send `username` (= e-mail) and `password` as form fields.
    5 failed attempts from one IP within 15 minutes -> the IP is banned for 1 hour.
    """
    _, pair = auth.login(form.username, form.password, client)
    return _token_response(pair)


@router.post("/refresh", response_model=TokenPairsResponse)
def api_refresh(body: RefreshRequest, auth: AuthSvc, client: Client):
    """Rotates the refresh token: the old one is revoked immediately. Reusing it revokes the family."""
    _, pair = auth.refresh(body.refresh_token, client)
    return _token_response(pair)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def api_logout(request: Request, body: LogoutRequest, auth: AuthSvc, client: Client):
    """Blacklists the current access token in Redis and revokes the given refresh token."""
    auth.logout(extract_access_token(request), body.refresh_token, client)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def api_logout_all(current: CurrentUser, auth: AuthSvc, client: Client):
    auth.logout_everywhere(current.user, client)


@router.post("/change-password", response_model=TokenPairsResponse)
def api_change_password(body: ChangePasswordRequest, current: CurrentUser, auth: AuthSvc, client: Client):
    """Signs out every other device and returns a fresh token pair for this one."""
    pair = auth.change_password(current.user, body.current_password, body.new_password, client)
    return _token_response(pair)


@router.get("/me", response_model=UserResponse)
def api_me(current: CurrentUser):
    return current.user


@router.get("/sessions", response_model=list[SessionResponse])
def api_sessions(current: CurrentUser, auth: AuthSvc):
    return [
        SessionResponse(jti=s.jti, ip_address=s.ip_address, user_agent=s.user_agent,
                        created_at=s.created_at.isoformat(), expires_at=s.expires_at.isoformat(),
                        is_current=s.jti == current.session_id)
        for s in auth.active_sessions(current.user.id)
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_revoke_session(session_id: str, current: CurrentUser, auth: AuthSvc, client: Client):
    """Signs out ONE device. Its access tokens stop working immediately (Redis session blacklist)."""
    auth.revoke_session(current.user, session_id, client)
