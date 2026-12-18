"""
Dependency Injection wiring (FastAPI's `Depends` ≈ Spring's @Autowired).

    Router  --Depends-->  Service  --creates-->  Repository  --uses-->  Session

FastAPI caches dependencies per request, so every service in ONE request shares
the SAME database session (= one unit of work / transaction).
"""
from typing import Annotated, List, Optional

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from core.database import get_db
from exceptions.domain import AuthError, ForbiddenError
from models.users import UserRole
from services.audit import AuditService
from services.auth import AuthenticatedUser, AuthService, ClientInfo
from services.blacklists import IpBlacklistService
from services.cart import CartService
from services.notifications.service import NotificationService
from services.orders.checkout import CheckoutFacade
from services.orders.service import OrderService
from services.products import ProductService

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"

# Only used so Swagger UI shows the "Authorize" button. auto_error=False because
# browsers send the token in a cookie instead; real validation is in get_current_user.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


# ---------------------------------------------------------------- request info
def get_client(request: Request) -> ClientInfo:
    """Client IP was resolved (proxy-aware) by the security middleware."""
    ip = getattr(request.state, "client_ip", None) or (request.client.host if request.client else "unknown")
    return ClientInfo(ip=ip, user_agent=request.headers.get("user-agent", ""))


Client = Annotated[ClientInfo, Depends(get_client)]


# ---------------------------------------------------------------- services
def get_auth_service(db: DbSession) -> AuthService:
    return AuthService(db)


def get_product_service(db: DbSession) -> ProductService:
    return ProductService(db)


def get_cart_service(db: DbSession) -> CartService:
    return CartService(db)


def get_order_service(db: DbSession) -> OrderService:
    return OrderService(db)


def get_checkout(db: DbSession) -> CheckoutFacade:
    return CheckoutFacade(db)


def get_notification_service(db: DbSession) -> NotificationService:
    return NotificationService(db)


def get_audit_service(db: DbSession) -> AuditService:
    return AuditService(db)


def get_ip_blacklist() -> IpBlacklistService:
    return IpBlacklistService()


AuthSvc = Annotated[AuthService, Depends(get_auth_service)]
ProductSvc = Annotated[ProductService, Depends(get_product_service)]
CartSvc = Annotated[CartService, Depends(get_cart_service)]
OrderSvc = Annotated[OrderService, Depends(get_order_service)]
CheckoutSvc = Annotated[CheckoutFacade, Depends(get_checkout)]
NotificationSvc = Annotated[NotificationService, Depends(get_notification_service)]
AuditSvc = Annotated[AuditService, Depends(get_audit_service)]
IpBlacklistSvc = Annotated[IpBlacklistService, Depends(get_ip_blacklist)]


# ---------------------------------------------------------------- authentication
def extract_access_token(request: Request) -> Optional[str]:
    """`Authorization: Bearer` (API clients, Swagger) wins over the cookie (browser)."""
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(ACCESS_COOKIE)


def get_current_user_optional(request: Request, auth: AuthSvc) -> Optional[AuthenticatedUser]:
    token = extract_access_token(request)
    if not token:
        return None
    try:
        return auth.verify_access_token(token)
    except AuthError as error:
        request.state.auth_error = error.reason  # lets the page say "session expired"
        return None


def get_current_user(request: Request, auth: AuthSvc,
                     _: Annotated[Optional[str], Depends(oauth2_scheme)] = None) -> AuthenticatedUser:
    token = extract_access_token(request)
    if not token:
        raise AuthError("Not authenticated", reason="missing")
    return auth.verify_access_token(token)


class RoleChecker:
    """
    Callable dependency (same idea as in the summer project):
        dependencies=[Depends(RoleChecker([UserRole.ADMIN]))]
    """

    def __init__(self, allowed_roles: List[UserRole]):
        self.allowed_roles = {role.value for role in allowed_roles}

    def __call__(self, current: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> AuthenticatedUser:
        if current.user.role not in self.allowed_roles:
            raise ForbiddenError("You do not have enough permissions to access this resource")
        return current


require_admin = RoleChecker([UserRole.ADMIN])
require_staff = RoleChecker([UserRole.ADMIN, UserRole.MANAGER])

OptionalUser = Annotated[Optional[AuthenticatedUser], Depends(get_current_user_optional)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
StaffUser = Annotated[AuthenticatedUser, Depends(require_staff)]
AdminUser = Annotated[AuthenticatedUser, Depends(require_admin)]
