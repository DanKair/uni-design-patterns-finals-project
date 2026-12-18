"""
Application settings.

All values are read from environment variables or from the `.env` file
(see `.env.sample`). Nothing secret is hard-coded in the source code.

PATTERN: Singleton
    `settings` is created ONCE when this module is first imported. Python caches
    modules, so every `from core.config import settings` returns the same object.
"""
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # --- General -------------------------------------------------------------
    APP_NAME: str = "ElectroMarket"
    DEBUG_ENABLED: bool = False

    # --- Database ------------------------------------------------------------
    DATABASE_URL: str = "sqlite:///./electro_market.db"

    # --- Redis ---------------------------------------------------------------
    # Empty REDIS_URL -> an in-memory fake Redis is used (handy for local runs & tests).
    # Example: redis://localhost:6379
    REDIS_URL: str = ""

    # --- JWT -----------------------------------------------------------------
    SECRET_KEY: str = Field(default="change-me-in-.env-please-use-64-random-chars-0000000000000000")
    ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "electromarket"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15      # assignment: 15–25 minutes
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    HTTPS_ENABLED: bool = False                # True -> cookies get the `Secure` flag

    # --- Brute-force protection & rate limiting -------------------------------
    MAX_FAILED_LOGINS: int = 5                 # failed logins per IP ...
    FAILED_LOGIN_WINDOW_SECONDS: int = 15 * 60 # ... inside this window ...
    AUTO_BAN_HOURS: int = 1                    # ... ban the IP for this long
    RATE_LIMIT_PER_MINUTE: int = 120           # general requests per IP per minute
    AUTH_RATE_LIMIT_PER_MINUTE: int = 20       # stricter limit for /auth endpoints

    # --- Order fulfilment demo -------------------------------------------------
    # A SHIPPED order becomes DELIVERED automatically after this many seconds (0 = disabled).
    AUTO_DELIVER_AFTER_SECONDS: int = 40

    # IPs of reverse proxies we trust to set X-Forwarded-For (e.g. "127.0.0.1,10.0.0.2").
    # Without this, anyone could fake their IP by sending the header themselves.
    TRUSTED_PROXIES: str = ""

    # --- Demo accounts created on first start --------------------------------
    ADMIN_EMAIL: str = "admin@electromarket.kz"
    ADMIN_PASSWORD: str = "Admin12345!"
    MANAGER_EMAIL: str = "manager@electromarket.kz"
    MANAGER_PASSWORD: str = "Manager12345!"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("ACCESS_TOKEN_EXPIRE_MINUTES")
    @classmethod
    def access_token_lifetime_in_range(cls, minutes: int) -> int:
        # Requirement: short-lived access tokens (15–25 minutes)
        if not 15 <= minutes <= 25:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be between 15 and 25")
        return minutes

    @field_validator("SECRET_KEY")
    @classmethod
    def secret_key_long_enough(cls, key: str) -> str:
        # HS256 keys shorter than 32 bytes can be brute-forced (RFC 7518 §3.2)
        if len(key) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters")
        return key

    @property
    def trusted_proxies(self) -> set[str]:
        return {ip.strip() for ip in self.TRUSTED_PROXIES.split(",") if ip.strip()}


settings = Settings()
