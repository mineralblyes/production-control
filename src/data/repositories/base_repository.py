# base_repository.py — общие асинхронные CRUD-операции для всех ORM-моделей

from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession



T = TypeVar("T")


class BaseRepository(Generic[T]):

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        self.session = session
        self.model = model


    async def create(self, **kwargs):
        instance = self.model(**kwargs)
        self.session.add(instance)

        await self.session.commit()
        await self.session.refresh(instance)
        return instance


    async def find_all(
        self,
        limit: int = 20,
        offset: int = 0,
    ) -> list[T]:
        """Получить все записи с пагинацией"""

        query = (
            select(self.model)
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())


    async def find_by_id(self, id: int) -> T | None:
        """Получить по ID"""
        return await self.session.get(self.model, id)
        


    async def update(self, id: int, **kwargs):
        instance = await self.find_by_id(id)
        if instance is None:
            return False
        else:
            for key, value in kwargs.items():
                setattr(instance, key, value)

        await self.session.commit()
        await self.session.refresh(instance)
        return instance


    async def delete(self, id: int):
        instance = await self.find_by_id(id)
        if instance is None:
            return False
        else:
            await self.session.delete(instance)
            await self.session.commit()
            return True