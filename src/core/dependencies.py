"""
**Что это:** композиционный корень API — место сборки экземпляров для HTTP-запроса.

**Зачем отдельно:** router не должен знать, как открыть сессию, создать repository и сконструировать service.
Если способ создания клиента или repository изменится, endpoints останутся прежними.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..data.repositories.batch_repository import BatchRepository
from ..data.repositories.webhook_repository import WebhookRepository
from ..data.repositories.work_center_repository import WorkCenterRepository
from ..domain.services.batch_service import BatchService
from .database import get_db


def get_batch_service(session: Annotated[AsyncSession, Depends(get_db)]) -> BatchService:
    return BatchService(BatchRepository(session), WorkCenterRepository(session), WebhookRepository(session))
