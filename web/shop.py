"""Public catalog pages (server-rendered HTML)."""
from fastapi import APIRouter

from core.dependencies import ProductSvc
from core.web import PageCtx
from services.products import SORT_STRATEGIES

router = APIRouter(tags=["Web · Shop"], include_in_schema=False)

SORT_LABELS = {key: strategy.label for key, strategy in SORT_STRATEGIES.items()}


@router.get("/")
def home(page: PageCtx, products: ProductSvc):
    popular = products.catalog(sort="popular")
    return page.render("products/home.html",
                       popular=popular[:10],
                       deals=[p for p in popular if p.discount_percent][:5])


@router.get("/catalog")
def catalog(page: PageCtx, products: ProductSvc, q: str = "", category: str = "", sort: str = "popular"):
    return page.render("products/catalog.html",
                       products=products.catalog(q, category, sort),
                       q=q, sort=sort if sort in SORT_LABELS else "popular", sort_labels=SORT_LABELS,
                       active_category=products.category_by_slug(category))


@router.get("/products/{product_id}")
def product_detail(product_id: int, page: PageCtx, products: ProductSvc):
    product = products.get_by_id(product_id)  # NotFoundError -> 404 page via global handler
    return page.render("products/detail.html", product=product, related=products.related(product))
