


from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .base_repository import BaseRepository
from ..models.product import Product


class ProductRepository(BaseRepository[Product]):

    def __init__(self, session: AsyncSession):
        super().__init__(session, Product)

    async def create_missing(self, batch_id: int, codes: list[str]) -> set[str]:
        if not codes:
            return set()

        statement = (
            insert(Product)
            .on_conflict_do_nothing(index_elements=[Product.unique_code])
            .returning(Product.unique_code)
        )
        rows = [{"batch_id": batch_id, "unique_code": code} for code in sorted(set(codes))]
        return set(await self.session.scalars(statement, rows))
        

    def aggregate_by_one(self,):
        pass
