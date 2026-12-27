


from datetime import datetime

from sqlalchemy import select, update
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
        

    async def find_by_code(self, code: str) -> Product | None:
        return await self.session.scalar(select(Product).where(Product.unique_code == code))

    async def find_by_codes(self, codes: list[str]) -> list[Product]:
        return list(await self.session.scalars(select(Product).where(Product.unique_code.in_(codes))))

    async def aggregate_codes(
        self,
        batch_id: int,
        codes: list[str],
        aggregated_at: datetime,
    ) -> list[Product]:
        statement = (
            update(Product)
            .where(
                Product.batch_id == batch_id,
                Product.unique_code.in_(codes),
                Product.is_aggregated.is_(False),
            )
            .values(is_aggregated=True, aggregated_at=aggregated_at)
            .returning(Product)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        return list(await self.session.scalars(statement))
