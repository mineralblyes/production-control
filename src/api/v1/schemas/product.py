from datetime import datetime, date

from pydantic import BaseModel, Field, model_validator



class ProductBase(BaseModel):
    pass


class ProductRead(BaseModel):
    id: int
    unique_code: str
    is_aggregated: bool
    aggregated_at: datetime | None


class ProductCreate(BaseModel):
    pass



class ShowProduct(BaseModel):
    """Схема для отображения продукции"""
    batch_id: int
    unique_codes: list


class ProductUpdate(BaseModel):
    pass



