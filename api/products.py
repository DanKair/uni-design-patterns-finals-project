from fastapi import APIRouter, Depends, Query, Response, status

from core.dependencies import ProductSvc, require_staff
from schemas.products import CategoryResponse, ProductCreate, ProductResponse, ProductUpdate

router = APIRouter(prefix="/api", tags=["API · Catalog"])


@router.get("/categories", response_model=list[CategoryResponse])
def api_categories(service: ProductSvc):
    return service.list_categories()


@router.get("/products", response_model=list[ProductResponse])
def api_list_products(
    service: ProductSvc,
    q: str = Query(default="", max_length=100),
    category: str = "",
    sort: str = Query(default="popular", description="popular | price_asc | price_desc | rating | new"),
):
    return service.catalog(q, category, sort)


@router.get("/products/{product_id}", response_model=ProductResponse)
def api_get_product(product_id: int, service: ProductSvc):
    return service.get_by_id(product_id)


# ---- staff only (manager / admin) -------------------------------------------
@router.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(require_staff)])
def api_create_product(product_data: ProductCreate, service: ProductSvc):
    return service.create(product_data.model_dump())


@router.put("/products/{product_id}", response_model=ProductResponse, dependencies=[Depends(require_staff)])
def api_update_product(product_id: int, product_data: ProductUpdate, service: ProductSvc):
    return service.update(product_id, product_data.model_dump())


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT,
               dependencies=[Depends(require_staff)])
def api_delete_product(product_id: int, service: ProductSvc):
    service.delete(product_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
