"""
Global exception handlers (≈ Spring's @ControllerAdvice).

One place converts domain exceptions into HTTP:
  * /api/* requests       -> JSON  {"detail": ..., "reason": ...}
  * browser page requests -> HTML error page, or redirect to login for 401
"""
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from core.dependencies import ACCESS_COOKIE
from core.web import redirect, templates
from exceptions.domain import AppError, AuthError, TooManyRequestsError


def _is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def _error_page(request: Request, status: int, message: str):
    return templates.TemplateResponse(
        request, "errors/error.html",
        {"status": status, "message": message, "user": None, "categories": [],
         "cart_count": 0, "unread_count": 0, "flash": None},
        status_code=status,
    )


def register_exception_handlers(app: FastAPI) -> None:

    @app.exception_handler(AuthError)
    async def handle_auth_error(request: Request, error: AuthError):
        if _is_api(request):
            return JSONResponse(
                {"detail": error.message, "reason": error.reason}, status_code=401,
                headers={"WWW-Authenticate": f'Bearer error="invalid_token", error_description="{error.reason}"'},
            )
        # Browser: go to the login page and come back afterwards
        target = request.url.path if request.method == "GET" else "/"
        response = redirect(f"/auth/login?next={quote(target)}&reason={error.reason}")
        response.delete_cookie(ACCESS_COOKIE, path="/")
        return response

    @app.exception_handler(TooManyRequestsError)
    async def handle_rate_limit(request: Request, error: TooManyRequestsError):
        return JSONResponse({"detail": error.message}, status_code=429,
                            headers={"Retry-After": str(error.retry_after)})

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, error: AppError):
        if _is_api(request):
            return JSONResponse({"detail": error.message}, status_code=error.status_code)
        return _error_page(request, error.status_code, error.message)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, error: StarletteHTTPException):
        if _is_api(request):
            return JSONResponse({"detail": error.detail}, status_code=error.status_code)
        message = "Page not found." if error.status_code == 404 else str(error.detail)
        return _error_page(request, error.status_code, message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, error: RequestValidationError):
        if _is_api(request):
            return JSONResponse({"detail": jsonable_encoder(error.errors())}, status_code=422)
        return _error_page(request, 400, "Invalid request.")
