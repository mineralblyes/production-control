from ..models.work_center import WorkCenter



from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .base_repository import BaseRepository


class WorkCenterRepository(BaseRepository[WorkCenter]):
    
    def __init__(self, session: AsyncSession):
        super().__init__(session, WorkCenter)



    async def find_work_center_by_identifier(
        self, identifier: str
    ) -> WorkCenter | None:
        result = await self.session.execute(
            select(WorkCenter).where(WorkCenter.identifier == identifier)
        )
        return result.scalar_one_or_none()



    async def get_or_create_work_center(
        self, name: str, identifier: str
    ) -> WorkCenter:
        result = await self.session.execute(
            insert(WorkCenter)
            .values(name=name, identifier=identifier)
            .on_conflict_do_nothing(index_elements=[WorkCenter.identifier])
            .returning(WorkCenter)
        )
        center = result.scalar_one_or_none()
        if center is not None:
            return center
        center = await self.find_work_center_by_identifier(identifier)
        if center is None:
            raise RuntimeError("Рабочий центр не найден после конфликта вставки")
        return center
