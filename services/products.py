"""
Product catalog service.

PATTERN: Strategy (again, for sorting) — the same idea as in the summer project's
`core/strategies.py`: each sort order is a tiny object that returns an ORDER BY
clause. The repository applies it without knowing which sort was chosen.
"""
from abc import ABC, abstractmethod
from typing import Optional

from sqlalchemy.orm import Session

from exceptions.domain import NotFoundError, ValidationError
from models.products import Product
from repositories.products import CategoryRepository, ProductRepository


# ------------------------------------------------------------------ sorting strategies
class ProductSortingStrategy(ABC):
    label: str

    @abstractmethod
    def order_by(self) -> tuple:
        ...


class SortByPopularity(ProductSortingStrategy):
    label = "Popular"

    def order_by(self):
        return (Product.reviews_count.desc(),)


class SortByPriceAsc(ProductSortingStrategy):
    label = "Cheaper first"

    def order_by(self):
        return (Product.price.asc(),)


class SortByPriceDesc(ProductSortingStrategy):
    label = "Expensive first"

    def order_by(self):
        return (Product.price.desc(),)


class SortByRating(ProductSortingStrategy):
    label = "Top rated"

    def order_by(self):
        return (Product.rating.desc(), Product.reviews_count.desc())


class SortByNewest(ProductSortingStrategy):
    label = "New arrivals"

    def order_by(self):
        return (Product.id.desc(),)


# Whitelist: user input only SELECTS a strategy, it never reaches SQL text
SORT_STRATEGIES: dict[str, ProductSortingStrategy] = {
    "popular": SortByPopularity(),
    "price_asc": SortByPriceAsc(),
    "price_desc": SortByPriceDesc(),
    "rating": SortByRating(),
    "new": SortByNewest(),
}


class ProductService:
    def __init__(self, db: Session):
        self.db = db
        self.products = ProductRepository(db)
        self.categories = CategoryRepository(db)

    # ---- reading ----------------------------------------------------------
    def list_categories(self):
        return self.categories.all_ordered()

    def category_by_slug(self, slug: str):
        return self.categories.get_by_slug(slug) if slug else None

    def catalog(self, query: str = "", category: str = "", sort: str = "popular"):
        strategy = SORT_STRATEGIES.get(sort, SORT_STRATEGIES["popular"])
        return self.products.search(query=(query or "").strip()[:100], category_slug=category or "",
                                    order_by=strategy.order_by())

    def get_by_id(self, product_id: int) -> Product:
        product = self.products.get(product_id)
        if not product:
            raise NotFoundError(f"Product with id '{product_id}' does not exist.")
        return product

    def related(self, product: Product):
        return self.products.related(product)

    # ---- writing (manager / admin) -----------------------------------------
    def _validate(self, data: dict) -> dict:
        """Business rules that Pydantic can't express alone."""
        if data.get("old_price") is not None and data["old_price"] <= data["price"]:
            raise ValidationError("Old price must be greater than the current price.")
        if self.categories.get(data["category_id"]) is None:
            raise ValidationError(f"Category with id '{data['category_id']}' does not exist.")
        image_url = data.get("image_url")
        if image_url and not image_url.startswith(("https://", "/static/")):
            raise ValidationError("Image URL must start with https://")
        return data

    def create(self, data: dict) -> Product:
        product = self.products.add(Product(**self._validate(data)))
        self.db.commit()
        return product

    def update(self, product_id: int, data: dict) -> Product:
        product = self.get_by_id(product_id)
        for key, value in self._validate(data).items():
            setattr(product, key, value)
        self.db.commit()
        return product

    def delete(self, product_id: int) -> None:
        self.products.delete(self.get_by_id(product_id))
        self.db.commit()

    def low_stock(self, threshold: int = 3):
        return [p for p in self.catalog(sort="new") if p.stock_quantity <= threshold]

    @staticmethod
    def specs_to_text(product: Optional[Product]) -> str:
        return "\n".join(f"{k}: {v}" for k, v in (product.specs or {}).items()) if product else ""
