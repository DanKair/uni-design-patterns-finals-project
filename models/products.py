from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import JSON, CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

if TYPE_CHECKING:
    from models.categories import Category


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        # Database-level safety net: even a buggy service can't create negative stock
        CheckConstraint("stock_quantity >= 0", name="ck_products_stock_non_negative"),
        CheckConstraint("price > 0", name="ck_products_price_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), nullable=False, index=True)

    # Money is stored as INTEGER tenge (no floats -> no 0.1 + 0.2 rounding errors)
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    old_price: Mapped[Optional[int]] = mapped_column(Integer)

    stock_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rating: Mapped[float] = mapped_column(Float, default=0)
    reviews_count: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text, default="")
    specs: Mapped[dict] = mapped_column(JSON, default=dict)
    image_url: Mapped[Optional[str]] = mapped_column(String(500))

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships (lazy="joined": category is almost always shown with the product)
    category: Mapped["Category"] = relationship(back_populates="products", lazy="joined")

    # ---- computed values used by templates and API responses ----
    @property
    def in_stock(self) -> bool:
        return self.stock_quantity > 0

    @property
    def discount_percent(self) -> int:
        if self.old_price and self.old_price > self.price:
            return round((self.old_price - self.price) * 100 / self.old_price)
        return 0

    @property
    def monthly_payment(self) -> int:
        """Kaspi-style 0-0-12 instalment: price split over 12 months (rounded up)."""
        return -(-self.price // 12)

    @property
    def category_name(self) -> str:
        return self.category.name

    @property
    def category_slug(self) -> str:
        return self.category.slug

    @property
    def category_icon(self) -> str:
        return self.category.icon
