from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from schemas.products import ProductResponse


class CartAddRequest(BaseModel):
    product_id: int
    quantity: int = Field(default=1, ge=1, le=10)


class CartItemResponse(BaseModel):
    product: ProductResponse
    quantity: int
    subtotal: int

    model_config = ConfigDict(from_attributes=True)


class CartResponse(BaseModel):
    items: list[CartItemResponse]
    total: int
    item_count: int

    model_config = ConfigDict(from_attributes=True)


class CheckoutRequestSchema(BaseModel):
    shipping_address: str = Field(default="", max_length=300)
    shipping_method: Literal["standard", "express", "pickup"] = "standard"
    payment_method: Literal["kaspi", "card", "cash"] = "kaspi"
    promo_code: Optional[str] = Field(default=None, max_length=30)
    comment: Optional[str] = Field(default=None, max_length=500)

    model_config = {"extra": "forbid"}


class OrderItemResponse(BaseModel):
    product_id: Optional[int]
    product_name: str
    price_at_purchase: int
    quantity: int
    subtotal: int

    model_config = ConfigDict(from_attributes=True)


class PaymentResponse(BaseModel):
    provider: str
    status: str
    amount: int
    transaction_id: Optional[str]
    attempts: int

    model_config = ConfigDict(from_attributes=True)


class StatusHistoryResponse(BaseModel):
    from_status: Optional[str]
    to_status: str
    note: Optional[str]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrderResponse(BaseModel):
    id: int
    status: str
    subtotal: int
    discount: int
    shipping_cost: int
    total: int
    promo_code: Optional[str]
    shipping_method: str
    payment_method: str
    shipping_address: str
    created_at: datetime
    items: list[OrderItemResponse]
    payments: list[PaymentResponse]
    history: list[StatusHistoryResponse]

    model_config = ConfigDict(from_attributes=True)


class OrderStatusChangeRequest(BaseModel):
    action: Literal["pay", "ship", "deliver", "cancel"]
    note: Optional[str] = Field(default=None, max_length=300)
