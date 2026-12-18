from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

# Handles Circular Import Issue
if TYPE_CHECKING:
    from models.orders import Order


class UserRole(str, Enum):
    CUSTOMER = "customer"  # Shopper buying electronics
    MANAGER = "manager"    # Staff: catalog, stock and order fulfilment
    ADMIN = "admin"        # Full access: everything above + security (IP bans, audit log)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=UserRole.CUSTOMER.value)
    is_active: Mapped[bool] = mapped_column(default=True)

    # Every access token carries this number in its "ver" claim.
    # "Log out everywhere" increments it -> all previously issued access tokens die at once.
    token_version: Mapped[int] = mapped_column(default=0)

    # Timestamping for auditing
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    orders: Mapped[List["Order"]] = relationship(back_populates="user")

    @property
    def is_staff(self) -> bool:
        return self.role in (UserRole.MANAGER.value, UserRole.ADMIN.value)

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN.value

    @property
    def first_name(self) -> str:
        return self.full_name.split(" ")[0]
