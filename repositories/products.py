from typing import Optional, Sequence

from sqlalchemy import or_, select, update

from models.categories import Category
from models.products import Product
from repositories.base import BaseRepository


class CategoryRepository(BaseRepository[Category]):
    model = Category

    def all_ordered(self) -> Sequence[Category]:
        return self.db.execute(select(Category).order_by(Category.id)).scalars().all()

    def get_by_slug(self, slug: str) -> Optional[Category]:
        return self.db.execute(select(Category).where(Category.slug == slug)).scalar_one_or_none()


class ProductRepository(BaseRepository[Product]):
    model = Product

    def search(self, *, query: str = "", category_slug: str = "", order_by=None,
               limit: int = 60, offset: int = 0) -> Sequence[Product]:
        """
        Filtering lives here; SORTING comes from a Strategy object (services/products.py)
        that hands us a ready ORDER BY clause.
        """
        stmt = select(Product).join(Product.category)
        if query:
            pattern = f"%{query}%"  # bound parameter -> safe from SQL injection
            stmt = stmt.where(or_(Product.name.ilike(pattern), Product.brand.ilike(pattern)))
        if category_slug:
            stmt = stmt.where(Category.slug == category_slug)
        if order_by is not None:
            stmt = stmt.order_by(*order_by)
        return self.db.execute(stmt.limit(limit).offset(offset)).scalars().all()

    def related(self, product: Product, limit: int = 4) -> Sequence[Product]:
        return self.db.execute(
            select(Product)
            .where(Product.category_id == product.category_id, Product.id != product.id)
            .order_by(Product.rating.desc())
            .limit(limit)
        ).scalars().all()

    def decrement_stock(self, product_id: int, quantity: int) -> bool:
        """
        Atomic "check AND decrement" in ONE SQL statement:
            UPDATE products SET stock = stock - :q WHERE id = :id AND stock >= :q
        If two customers buy the last item at the same moment, only one UPDATE matches.
        """
        result = self.db.execute(
            update(Product)
            .where(Product.id == product_id, Product.stock_quantity >= quantity)
            .values(stock_quantity=Product.stock_quantity - quantity)
        )
        return result.rowcount == 1

    def increment_stock(self, product_id: int, quantity: int) -> None:
        self.db.execute(
            update(Product)
            .where(Product.id == product_id)
            .values(stock_quantity=Product.stock_quantity + quantity)
        )
