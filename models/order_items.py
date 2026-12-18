from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

if TYPE_CHECKING:
    from models.orders import Order


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    # SET NULL: deleting a product later must not destroy order history
    product_id: Mapped[Optional[int]] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))

    # Snapshots taken at purchase moment (prices and names change over time)
    product_name: Mapped[str] = mapped_column(String(200))
    price_at_purchase: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer, default=1)

    # Relationships
    order: Mapped["Order"] = relationship(back_populates="items")

    @property
    def subtotal(self) -> int:
        return self.price_at_purchase * self.quantity
