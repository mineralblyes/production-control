"""
**Что это:** композиционный корень API — место сборки экземпляров для HTTP-запроса.

**Зачем отдельно:** router не должен знать, как открыть сессию, создать repository и сконструировать service.
Если способ создания клиента или repository изменится, endpoints останутся прежними.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..data.repositories.batch_repository import BatchRepository
from ..data.repositories.product_repository import ProductRepository
from ..data.repositories.webhook_repository import WebhookRepository
from ..data.repositories.work_center_repository import WorkCenterRepository
from ..domain.services.batch_service import BatchService
from ..domain.services.file_task_service import FileTaskService
from ..domain.services.product_service import ProductService
from ..domain.services.webhook_service import WebhookService
from .database import get_db



def get_batch_service(session: Annotated[AsyncSession, Depends(get_db)]) -> BatchService:
    return BatchService(
        BatchRepository(session),
        WorkCenterRepository(session),
        get_webhook_service(session),
    )


def get_product_service(session: Annotated[AsyncSession, Depends(get_db)]) -> ProductService:
    return ProductService(
        BatchRepository(session),
        ProductRepository(session),
        get_webhook_service(session),
    )


def get_webhook_service(session: Annotated[AsyncSession, Depends(get_db)]) -> WebhookService:
    return WebhookService(WebhookRepository(session))


def get_file_task_service(session: Annotated[AsyncSession, Depends(get_db)]) -> FileTaskService:
    return FileTaskService(BatchRepository(session))


def get_batch_repository(session: Annotated[AsyncSession, Depends(get_db)]) -> BatchRepository:
    return BatchRepository(session)
