


from sqlalchemy.ext.asyncio import AsyncSession

from .base_repository import BaseRepository
from ..models.product import Product


class ProductRepository(BaseRepository):

    def __init__(self, session: AsyncSession, model: Product):
        super().__init__(session, Product)
        

    def aggregate_by_one(self,):
        pass