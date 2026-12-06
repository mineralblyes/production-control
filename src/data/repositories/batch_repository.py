from ..models.work_center import WorkCenter
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.batch import Batch
from ..models.product import Product
from .base_repository import BaseRepository


class BatchRepository(BaseRepository[Batch]):
    
    def __init__(self, session: AsyncSession):
        super().__init__(session, Batch)

    async def find_for_update(self, batch_id: int) -> Batch | None:
        if not -2_147_483_648 <= batch_id <= 2_147_483_647:
            return None
        return await self.session.get(Batch, batch_id, with_for_update=True)

    async def find_details(
        self, batch_id: int, *, for_update: bool = False,
    ) -> tuple[Batch, WorkCenter, list[Product]] | None:
        if not -2_147_483_648 <= batch_id <= 2_147_483_647:
            return None

        query = select(Batch, WorkCenter).join(WorkCenter).where(Batch.id == batch_id)
        if for_update:
            query = query.with_for_update(of=Batch)
        result = await self.session.execute(query)
        row = result.one_or_none()
        if row is None:
            return None

        batch, work_center = row
        products = await self.session.scalars(
            select(Product).where(Product.batch_id == batch_id).order_by(Product.id)
        )
        return batch, work_center, list(products)

    async def create_if_missing(self, **values) -> Batch | None:
        result = await self.session.execute(
            insert(Batch)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[Batch.batch_number, Batch.batch_date])
            .returning(Batch)
        )
        return result.scalar_one_or_none()


    async def find_by_number_and_date(
        self,
        batch_number: int,
        batch_date: date,
        ) -> Batch | None:
        
        query = select(Batch)

        if batch_number is not None:
            query = query.where(Batch.batch_number == batch_number)

        if batch_date is not None:
            query = query.where(Batch.batch_date == batch_date)

        result = await self.session.execute(query)
        return result.scalar_one_or_none()




    async def find_by_filters(
        self,
        is_closed: bool | None = None,
        batch_number: int | None = None,
        batch_date: date | None = None,
        batch_date_from: date | None = None,
        batch_date_to: date | None = None,
        work_center_identifier: str | None = None,
        shift: str | None = None,
        offset: int = 0,
        limit: int = 20,
        ) -> tuple[list[tuple[Batch, WorkCenter]], int]:
        
        query = select(Batch, WorkCenter).join(WorkCenter)

        if is_closed is not None:
            query = query.where(Batch.is_closed == is_closed)

        if batch_number is not None:
            query = query.where(Batch.batch_number == batch_number)

        if batch_date is not None:
            query = query.where(Batch.batch_date == batch_date)

        if batch_date_from is not None:
            query = query.where(Batch.batch_date >= batch_date_from)

        if batch_date_to is not None:
            query = query.where(Batch.batch_date <= batch_date_to)

        if work_center_identifier is not None:
            query = query.where(WorkCenter.identifier == work_center_identifier)


        if shift is not None:
            query = query.where(Batch.shift == shift)

        # Считаем все подходящие партии до ограничения страницы.
        count_query = select(func.count()).select_from(query.with_only_columns(Batch.id).subquery())
        total = await self.session.scalar(count_query) or 0
        if offset >= total:
            return [], total

        query = (
            query
            .order_by(Batch.created_at.desc(), Batch.id.desc())
            .limit(limit)
            .offset(offset)
            )

        result = await self.session.execute(query)
        return [(batch, work_center) for batch, work_center in result], total

    
