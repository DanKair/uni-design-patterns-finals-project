"""
Authentication service: registration, login, token issuing, refresh, revocation.

Token model
-----------
* ACCESS token  - JWT, lives 15–25 min, sent on every request (cookie or Bearer header).
* REFRESH token - opaque random string, lives 7 days, stored HASHED in the DB,
                  only used to get a new access token.

Revocation layers (cheapest check first)
----------------------------------------
1. EXPIRY            JWT `exp` claim — the token dies by itself.
2. TOKEN BLACKLIST   logout puts the token's `jti` (and session `sid`) into Redis
                     -> rejected immediately, not 15 minutes later.
3. TOKEN VERSION     "log out everywhere" increments users.token_version
                     -> every token with an older `ver` is rejected.
4. ROTATION + REUSE  each refresh revokes the old refresh token. If a revoked one is
   DETECTION         presented again, it was stolen -> the whole family is revoked.
"""
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from sqlalchemy.orm import Session

from core.clock import utcnow
from core.config import settings
from core.security import (DUMMY_PASSWORD_HASH, create_access_token, decode_access_token,
                           generate_refresh_token, get_password_hash, hash_token, verify_password)
from exceptions.domain import AuthError, ConflictError, ValidationError
from models.tokens import RefreshToken
from models.users import User, UserRole
from repositories.tokens import RefreshTokenRepository
from repositories.users import UserRepository
from services.audit import AuditService
from services.blacklists import IpBlacklistService, TokenBlacklistService


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    access_expires_at: int
    refresh_token: str
    refresh_expires_at: int


@dataclass(frozen=True)
class AuthenticatedUser:
    """What endpoints receive after a successful token check."""
    user: User
    jti: str
    session_id: str
    expires_at: int


@dataclass(frozen=True)
class ClientInfo:
    """Who is calling: used for audit log, brute-force protection and the sessions page."""
    ip: str
    user_agent: str = ""


class AuthService:
    def __init__(self, db: Session,
                 token_blacklist: Optional[TokenBlacklistService] = None,
                 ip_blacklist: Optional[IpBlacklistService] = None):
        self.db = db
        self.users = UserRepository(db)
        self.refresh_tokens = RefreshTokenRepository(db)
        self.audit = AuditService(db)
        # Dependencies can be injected (tests), default to the Redis-backed ones
        self.token_blacklist = token_blacklist or TokenBlacklistService()
        self.ip_blacklist = ip_blacklist or IpBlacklistService()

    # ================================================================ register / login
    def register(self, *, email: str, full_name: str, password: str, client: ClientInfo,
                 role: UserRole = UserRole.CUSTOMER) -> User:
        """
        Algorithm FLOW:
        1. Normalize e-mail (case-insensitive uniqueness).
        2. Check that the e-mail is free.
        3. Hash the password (Argon2id) and save the user.
        4. Write an audit record.
        """
        email = email.strip().lower()
        if self.users.get_by_email(email):
            raise ConflictError("Email already registered")

        user = self.users.add(User(
            email=email,
            full_name=full_name.strip(),
            password_hash=get_password_hash(password),
            role=role.value,
        ))
        self.db.commit()
        self.audit.log("user.registered", user_id=user.id, ip=client.ip, role=user.role)
        return user

    def authenticate(self, email: str, password: str, client: ClientInfo) -> User:
        """
        Algorithm FLOW:
        1. Look the user up by e-mail.
        2. ALWAYS verify a hash (dummy one if the user doesn't exist) -> constant timing.
        3. On failure: count the failure for this IP; auto-ban the IP after N failures.
        4. On success: reset the IP's failure counter.
        The error message is identical for "no such user" and "wrong password".
        """
        user = self.users.get_by_email((email or "").strip().lower())
        password_ok = verify_password(password or "", user.password_hash if user else DUMMY_PASSWORD_HASH)

        if not user or not password_ok or not user.is_active:
            banned = self.ip_blacklist.register_failed_login(client.ip)
            self.audit.log("auth.login_failed", user_id=user.id if user else None, ip=client.ip,
                           email=email[:120], auto_banned=banned)
            if banned:
                self.audit.log("security.ip_auto_banned", ip=client.ip, hours=settings.AUTO_BAN_HOURS)
            raise AuthError("Invalid email or password", reason="credentials")

        self.ip_blacklist.clear_failed_logins(client.ip)
        return user

    def login(self, email: str, password: str, client: ClientInfo) -> tuple[User, TokenPair]:
        user = self.authenticate(email, password, client)
        pair = self.issue_tokens(user, client)
        self.audit.log("auth.login", user_id=user.id, ip=client.ip)
        return user, pair

    # ================================================================ issuing tokens
    def _create_session(self, user: User, client: ClientInfo, family_id: Optional[str] = None
                        ) -> tuple[TokenPair, RefreshToken]:
        """Creates refresh-token row + matching access token. Caller commits."""
        raw_refresh = generate_refresh_token()
        record = self.refresh_tokens.add(RefreshToken(
            jti=str(uuid.uuid4()),
            user_id=user.id,
            token_hash=hash_token(raw_refresh),   # store only the hash!
            family_id=family_id or str(uuid.uuid4()),
            expires_at=utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            ip_address=client.ip,
            user_agent=(client.user_agent or "")[:255],
        ))
        access = create_access_token(user_id=user.id, role=user.role,
                                     token_version=user.token_version, session_id=record.jti)
        refresh_expires = int(time.time()) + settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
        return TokenPair(access.token, access.expires_at, raw_refresh, refresh_expires), record

    def issue_tokens(self, user: User, client: ClientInfo) -> TokenPair:
        self.refresh_tokens.purge_expired()  # cheap housekeeping on every login
        pair, _ = self._create_session(user, client)
        self.db.commit()
        return pair

    # ================================================================ verification
    def verify_access_token(self, token: str) -> AuthenticatedUser:
        """
        Algorithm FLOW (every protected request):
        1. Signature, expiry, issuer, type          -> core.security.decode_access_token
        2. Redis blacklist (token jti / session sid) -> logout & per-device sign-out
        3. User exists and is active                 -> deactivated accounts lose access
        4. Token version matches                     -> "log out everywhere"
        """
        payload = decode_access_token(token)

        if self.token_blacklist.is_revoked(payload["jti"], payload["sid"]):
            raise AuthError("Token has been revoked", reason="revoked")

        user = self.users.get(int(payload["sub"]))
        if user is None or not user.is_active:
            raise AuthError("User account is inactive or missing", reason="invalid")

        if payload.get("ver") != user.token_version:
            raise AuthError("Session was ended on all devices", reason="revoked")

        return AuthenticatedUser(user, payload["jti"], payload["sid"], payload["exp"])

    def peek_refresh_user(self, raw_refresh: Optional[str]) -> Optional[User]:
        """Read-only check used for the 'Continue as …' button on the login page."""
        if not raw_refresh:
            return None
        record = self.refresh_tokens.get_by_hash(hash_token(raw_refresh))
        return self.users.get(record.user_id) if record and record.is_active else None

    # ================================================================ refresh (rotation)
    def refresh(self, raw_refresh: Optional[str], client: ClientInfo) -> tuple[User, TokenPair]:
        """
        Refresh Flow:
        1. Verify the token was sent.
        2. Hash it and find the DB record.
        3. If the record is REVOKED -> reuse detected: revoke the whole family, bump
           token_version (kills access tokens too) and log a security event.
        4. If expired -> reject.
        5. Rotate: create a new session row in the same family and revoke the old one
           in ONE transaction (conditional UPDATE guards against parallel refreshes).
        """
        if not raw_refresh:
            raise AuthError("Refresh token missing", reason="missing")

        record = self.refresh_tokens.get_by_hash(hash_token(raw_refresh))
        if record is None:
            raise AuthError("Unknown refresh token", reason="invalid")

        if record.revoked_at is not None:
            self.refresh_tokens.revoke_family(record.family_id)
            self.users.bump_token_version(record.user_id)
            self.db.commit()
            self.audit.log("security.refresh_token_reuse", user_id=record.user_id, ip=client.ip,
                           family_id=record.family_id)
            raise AuthError("Session invalidated for security reasons. Please sign in again.",
                            reason="reuse")

        if record.expires_at <= utcnow():
            raise AuthError("Refresh token expired. Please log in again.", reason="expired")

        user = self.users.get(record.user_id)
        if user is None or not user.is_active:
            raise AuthError("User account is inactive or missing", reason="invalid")

        pair, new_record = self._create_session(user, client, family_id=record.family_id)
        if not self.refresh_tokens.revoke(record.jti, replaced_by=new_record.jti):
            self.db.rollback()
            raise AuthError("Refresh token already used", reason="reuse")
        self.db.commit()
        return user, pair

    # ================================================================ revocation
    def logout(self, access_token: Optional[str], raw_refresh: Optional[str], client: ClientInfo) -> None:
        """
        REVOCATION: user logs out on THIS device.
        - access token jti -> Redis blacklist (until its natural expiry)
        - refresh token    -> revoked in DB
        Never fails: logging out with an already-expired token is fine.
        """
        user_id = None
        if access_token:
            try:
                payload = decode_access_token(access_token)
                self.token_blacklist.blacklist_token(payload["jti"], payload["exp"])
                user_id = int(payload["sub"])
            except AuthError:
                pass
        if raw_refresh:
            record = self.refresh_tokens.get_by_hash(hash_token(raw_refresh))
            if record:
                self.refresh_tokens.revoke(record.jti)
                user_id = user_id or record.user_id
        self.db.commit()
        if user_id:
            self.audit.log("auth.logout", user_id=user_id, ip=client.ip)

    def logout_everywhere(self, user: User, client: ClientInfo) -> None:
        """REVOCATION: bump token_version (all access tokens) + revoke all refresh tokens."""
        self.users.bump_token_version(user.id)
        count = self.refresh_tokens.revoke_all_for_user(user.id)
        self.db.commit()
        self.audit.log("auth.logout_all", user_id=user.id, ip=client.ip, sessions=count)

    def active_sessions(self, user_id: int):
        return self.refresh_tokens.active_for_user(user_id)

    def revoke_session(self, user: User, session_id: str, client: ClientInfo) -> None:
        """REVOCATION: sign out ONE other device from the 'Active sessions' list."""
        record = self.refresh_tokens.get(session_id)
        if record is None or record.user_id != user.id:
            raise ValidationError("Session not found")
        self.refresh_tokens.revoke(session_id)
        self.db.commit()
        self.token_blacklist.revoke_session(session_id)   # its access tokens die immediately
        self.audit.log("auth.session_revoked", user_id=user.id, ip=client.ip, session=session_id)

    def change_password(self, user: User, current: str, new: str, client: ClientInfo) -> TokenPair:
        """Changing the password signs out every OTHER device and returns fresh tokens."""
        if not verify_password(current, user.password_hash):
            raise AuthError("Current password is incorrect", reason="credentials")
        user.password_hash = get_password_hash(new)
        self.users.bump_token_version(user.id)
        self.refresh_tokens.revoke_all_for_user(user.id)
        self.db.commit()
        self.db.refresh(user)
        self.audit.log("auth.password_changed", user_id=user.id, ip=client.ip)
        return self.issue_tokens(user, client)
