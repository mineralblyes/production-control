from typing import Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar('T')



class PaginationParams(BaseModel):
    """Параметры пагинации."""
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)
 

class PaginatedResponse(BaseModel, Generic[T]):
    """Generic схема для пагинированных ответов."""
    items: list[T]
    total: int = Field(..., description="Всего элементов")
    offset: int
    limit: int
