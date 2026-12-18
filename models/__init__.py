# CRITICAL: import every model HERE so SQLAlchemy registers them in Base.metadata
# before `Base.metadata.create_all()` runs in main.py.
from models.audit_logs import AuditLog
from models.carts import CartItem
from models.categories import Category
from models.notifications import Notification
from models.order_items import OrderItem
from models.orders import Order, OrderStatus, OrderStatusHistory
from models.payments import Payment, PaymentStatus
from models.products import Product
from models.tokens import RefreshToken
from models.users import User, UserRole

__all__ = [
    "AuditLog", "CartItem", "Category", "Notification", "OrderItem",
    "Order", "OrderStatus", "OrderStatusHistory", "Payment", "PaymentStatus", "Product",
    "RefreshToken", "User", "UserRole",
]
