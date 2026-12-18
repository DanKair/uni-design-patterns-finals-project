from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field

PriceKZT = Annotated[int, Field(gt=0, description="Whole tenge")]


class CategoryResponse(BaseModel):
    id: int
    name: str
    slug: str

    model_config = ConfigDict(from_attributes=True)


class ProductBase(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    brand: str = Field(min_length=1, max_length=60)
    category_id: int
    price: PriceKZT
    old_price: Optional[PriceKZT] = None
    stock_quantity: int = Field(ge=0)
    description: str = Field(default="", max_length=4000)
    specs: dict[str, str] = Field(default_factory=dict)
    image_url: Optional[str] = Field(default=None, max_length=500)


class ProductCreate(ProductBase):
    model_config = {"extra": "forbid"}


class ProductUpdate(ProductBase):
    model_config = {"extra": "forbid"}


class ProductResponse(ProductBase):
    id: int
    category_name: str
    discount_percent: int
    monthly_payment: int
    rating: float
    reviews_count: int

    # Modern Pydantic V2 way to enable ORM mode (from_attributes)
    model_config = ConfigDict(from_attributes=True)
