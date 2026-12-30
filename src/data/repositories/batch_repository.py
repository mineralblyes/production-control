from datetime import date, datetime

from sqlalchemy import BigInteger, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.batch import Batch
from ..models.product import Product
from ..models.work_center import WorkCenter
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
        limit: int | None = 20,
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

        if limit is None:
            result = await self.session.execute(
                query.order_by(Batch.created_at.desc(), Batch.id.desc())
            )
            rows = [(batch, work_center) for batch, work_center in result]
            return rows, len(rows)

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

    async def close_expired(self, now: datetime) -> list[Batch]:
        statement = (
            update(Batch)
            .where(Batch.is_closed.is_(False), Batch.shift_end < now)
            .values(is_closed=True, closed_at=now)
            .returning(Batch)
        )
        return list(await self.session.scalars(statement))

    async def find_statistics(self, batch_id: int) -> tuple[Batch, int, int] | None:
        if not -2_147_483_648 <= batch_id <= 2_147_483_647:
            return None

        rows = await self.find_statistics_by_ids([batch_id])
        return rows[0] if rows else None

    async def find_statistics_by_ids(self, batch_ids: list[int]) -> list[tuple[Batch, int, int]]:
        result = await self.session.execute(
            select(
                Batch,
                func.count(Product.id),
                func.count(Product.id).filter(Product.is_aggregated.is_(True)),
            )
            .outerjoin(Product, Product.batch_id == Batch.id)
            .where(Batch.id.in_(batch_ids))
            .group_by(Batch.id)
        )
        return [(batch, total, aggregated) for batch, total, aggregated in result]

    async def count_products(self, batch_ids: list[int]) -> dict[int, tuple[int, int]]:
        rows = await self.session.execute(
            select(
                Product.batch_id,
                func.count(),
                func.count().filter(Product.is_aggregated.is_(True)),
            )
            .where(Product.batch_id.in_(batch_ids))
            .group_by(Product.batch_id)
        )
        return {batch_id: (total, aggregated) for batch_id, total, aggregated in rows}

    async def dashboard_groups(self):
        products = (
            select(
                Product.batch_id,
                func.count().label("total"),
                func.count().filter(Product.is_aggregated.is_(True)).label("aggregated"),
            )
            .group_by(Product.batch_id)
            .subquery()
        )
        return (await self.session.execute(
            select(
                Batch.shift,
                WorkCenter.id,
                WorkCenter.identifier,
                WorkCenter.name,
                func.count(),
                func.count().filter(Batch.is_closed.is_(True)),
                func.coalesce(func.sum(products.c.total), 0).cast(BigInteger),
                func.coalesce(func.sum(products.c.aggregated), 0).cast(BigInteger),
            )
            .select_from(Batch)
            .join(WorkCenter, WorkCenter.id == Batch.work_center_id)
            .outerjoin(products, products.c.batch_id == Batch.id)
            .group_by(Batch.shift, WorkCenter.id, WorkCenter.identifier, WorkCenter.name)
        )).all()

    async def count_aggregated(
        self,
        start: datetime,
        end: datetime,
        work_center_name: str | None,
    ) -> int:
        query = select(func.count()).select_from(Product).where(
            Product.aggregated_at >= start, Product.aggregated_at < end
        )
        if work_center_name is not None:
            query = (
                query.join(Batch, Batch.id == Product.batch_id)
                .join(WorkCenter, WorkCenter.id == Batch.work_center_id)
                .where(WorkCenter.name == work_center_name)
            )
        return await self.session.scalar(query) or 0

    async def dashboard_today(
        self,
        start: datetime,
        end: datetime,
    ) -> dict[str, int]:
        counts = {}
        for name, column in (
            ("batches_created", Batch.created_at),
            ("batches_closed", Batch.closed_at),
            ("products_added", Product.created_at),
            ("products_aggregated", Product.aggregated_at),
        ):
            counts[name] = await self.session.scalar(
                select(func.count()).where(column >= start, column < end)
            ) or 0
        return counts

    
