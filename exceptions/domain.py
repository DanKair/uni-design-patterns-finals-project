"""
Domain exceptions.

Services raise THESE instead of FastAPI's HTTPException. That keeps the business
layer independent of HTTP (Dependency Inversion): the same service can be called
from a REST endpoint, an HTML page, a CLI script or a test.

One global handler in `exceptions/handlers.py` converts them into JSON (API)
or an HTML page / redirect (website).
"""


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(AppError):
    status_code = 422


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class AuthError(AppError):
    """401 — who are you? `reason` tells the UI WHY (expired, revoked, reuse...)."""
    status_code = 401

    def __init__(self, message: str = "Could not validate credentials", reason: str = "invalid"):
        super().__init__(message)
        self.reason = reason


class ForbiddenError(AppError):
    """403 — we know who you are, but you are not allowed to do this."""
    status_code = 403


class TooManyRequestsError(AppError):
    status_code = 429

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class PaymentError(AppError):
    """Payment provider declined or is unavailable (after all retries)."""
    status_code = 402


class InvalidTransitionError(AppError):
    """Raised by the Order State pattern when a status change is not allowed."""
    status_code = 409
