from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt


ProductCode = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]

class ProductBase(BaseModel):
    pass


class ProductRead(BaseModel):
    id: int
    unique_code: str
    is_aggregated: bool
    aggregated_at: datetime | None


class ProductCreate(BaseModel):
    batch_id: StrictInt
    unique_codes: list[ProductCode]


class ProductAggregate(BaseModel):
    unique_code: ProductCode


class ProductAggregateAsync(BaseModel):
    unique_codes: list[ProductCode] = Field(min_length=101)


class AggregationError(BaseModel):
    code: str
    reason: Literal["product_not_found", "wrong_batch", "already_aggregated"]


class AggregationResult(BaseModel):
    success: bool = True
    total: int
    aggregated: int
    failed: int
    errors: list[AggregationError]


class SkippedProduct(BaseModel):
    code: str
    reason: Literal["already_exists"] = "already_exists"


class ProductCreateResponse(BaseModel):
    created: int
    skipped: list[SkippedProduct]



class ShowProduct(BaseModel):
    """Схема для отображения продукции"""
    batch_id: int
    unique_codes: list


class ProductUpdate(BaseModel):
    pass



