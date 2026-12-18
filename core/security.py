"""
Low-level security helpers: password hashing, JWT encode/decode, opaque tokens.

These functions know NOTHING about the database or Redis — they are pure
helpers that services combine (Single Responsibility Principle).
"""
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

from core.config import settings
from exceptions.domain import AuthError

# Initialize the hasher with recommended settings (Argon2id — memory-hard, OWASP #1 choice)
password_hasher = PasswordHash.recommended()

# Pre-computed hash used when the e-mail does not exist, so "unknown e-mail" and
# "wrong password" take the SAME time (prevents user enumeration by timing).
DUMMY_PASSWORD_HASH = password_hasher.hash("timing-attack-dummy-password")


# ---------------------------------------------------------------- passwords
def get_password_hash(password: str) -> str:
    """Returns a hashed version of the plain password."""
    return password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Checks if the plain password matches the stored hash."""
    return password_hasher.verify(plain_password, hashed_password)


# ---------------------------------------------------------------- opaque refresh tokens
def generate_refresh_token() -> str:
    """Generates a long-lived, high-entropy random string (Opaque Token, 256 bits)."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Centralized utility to safely hash opaque tokens before storing them."""
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- JWT access tokens
@dataclass(frozen=True)
class AccessToken:
    token: str
    jti: str
    expires_at: int   # unix timestamp (seconds)


def create_access_token(*, user_id: int, role: str, token_version: int, session_id: str,
                        expires_delta: timedelta | None = None) -> AccessToken:
    """
    Creates a signed JWT access token.

    Claims:
        sub  - user id (JWT spec: "sub" must be a string)
        role - customer / manager / admin (UI hint; the server re-reads the role from DB)
        ver  - user's token_version (for "log out everywhere")
        sid  - session id = jti of the refresh token this access token belongs to
        jti  - unique id of THIS token (lets us blacklist exactly this token on logout)
        type - "access" (prevents using some other JWT as an access token)
        iat / exp / iss - issued at / expires at / issuer
    """
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    jti = uuid.uuid4().hex

    payload = {
        "sub": str(user_id),
        "role": role,
        "ver": token_version,
        "sid": session_id,
        "jti": jti,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": settings.JWT_ISSUER,
    }
    encoded_jwt = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return AccessToken(encoded_jwt, jti, payload["exp"])


def decode_access_token(token: str) -> dict:
    """
    Validates signature, expiry, issuer, required claims and token type.
    Raises AuthError with a machine-readable `reason` the UI can explain.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],  # pinned list: blocks the "alg": "none" attack
            issuer=settings.JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "jti", "sid", "type"]},
        )
    except jwt.ExpiredSignatureError:
        raise AuthError("Your session has expired. Please sign in again.", reason="expired")
    except jwt.InvalidTokenError:
        raise AuthError("Could not validate credentials", reason="invalid")

    if payload.get("type") != "access":
        raise AuthError("Wrong token type", reason="invalid")
    return payload
