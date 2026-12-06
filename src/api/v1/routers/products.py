from typing import Annotated

from fastapi import APIRouter, Depends

from ....core.dependencies import get_product_service
from ....domain.services.product_service import ProductService
from ..schemas.product import ProductCreate, ProductCreateResponse


router = APIRouter(prefix="/products", tags=["products"])


@router.post("", response_model=ProductCreateResponse, status_code=201)
async def create_products(
    data: ProductCreate,
    service: Annotated[ProductService, Depends(get_product_service)],
) -> ProductCreateResponse:
    return await service.create_products(data)
