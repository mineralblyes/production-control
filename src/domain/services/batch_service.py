import asyncio
import logging
from datetime import UTC, datetime

from ...api.v1.schemas.batch import BatchCreate, ShowBatch, SkippedBatch
from ...core.exceptions import AppException
from ...data.repositories.batch_repository import BatchRepository
from ...data.repositories.webhook_repository import WebhookRepository
from ...data.repositories.work_center_repository import WorkCenterRepository
from ...tasks.webhooks import send_webhook_delivery

logger = logging.getLogger(__name__)


class BatchService:

    def __init__(self,batch_repository: BatchRepository, work_center_repository: WorkCenterRepository, webhook_repository: WebhookRepository):
        self.batch_repository = batch_repository
        self.work_center_repository = work_center_repository
        self.webhook_repository = webhook_repository


    async def create_batch(
        self,
        batches: list[BatchCreate]):
        created = []
        skipped = []
        delivery_ids = []

        async with self.batch_repository.session.begin():
            for data in batches:
                async with self.batch_repository.session.begin_nested() as savepoint:
                    center = await self.work_center_repository.get_or_create_work_center(
                        identifier=data.work_center_identifier,
                        name=data.work_center_name,
                    )
                    batch = await self.batch_repository.create_if_missing(
                        is_closed=data.is_closed,
                        closed_at=datetime.now(UTC) if data.is_closed else None,
                        task_description=data.task_description,
                        work_center_id=center.id,
                        shift=data.shift,
                        team=data.team,
                        batch_number=data.batch_number,
                        batch_date=data.batch_date,
                        nomenclature=data.nomenclature,
                        ekn_code=data.ekn_code,
                        shift_start=data.shift_start,
                        shift_end=data.shift_end,
                    )
                    if batch is None:
                        await savepoint.rollback()
                        skipped.append(SkippedBatch(
                            batch_number=data.batch_number,
                            batch_date=data.batch_date,
                            reason="already_exists",
                        ))
                        continue
                    created_batch = ShowBatch.model_validate({
                        **data.model_dump(exclude={"work_center_name"}),
                        "id": batch.id,
                        "closed_at": batch.closed_at,
                        "work_center": {
                            "id": center.id,
                            "identifier": center.identifier,
                            "name": center.name,
                        },
                        "products": [],
                    })
                    created.append(created_batch)
                    delivery_ids.extend(await self.webhook_repository.create_deliveries(
                        "batch_created",
                        {
                            "event": "batch_created",
                            "data": created_batch.model_dump(mode="json"),
                            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                        },
                    ))

        for delivery_id in delivery_ids:
            try:
                await asyncio.to_thread(send_webhook_delivery.delay, delivery_id)
            except Exception:
                logger.exception("Не удалось поставить webhook-доставку %s в очередь", delivery_id)
        return {"created": created, "skipped": skipped}







    async def get_batch(self, batch_id: int) -> ShowBatch:
        details = await self.batch_repository.find_details(batch_id)
        if details is None:
            raise AppException("Партия не найдена", status_code=404, code="batch_not_found")

        batch, work_center, products = details
        return ShowBatch.model_validate(
            {
                **vars(batch),
                "work_center_identifier": work_center.identifier,
                "work_center": work_center,
                "products": products,
            },
            from_attributes=True,
        )





    # async def update_batch() -> ShowBatch:
    #     """
    #     Обновить книгу.

    #     Обновляются только переданные поля.
    #     """

    #     return






    # async def delete_batch(self,) -> None:
    #     """
    #     Удалить книгу.

    #     Raises:
    #         BookNotFoundException: Если партия не найдена
    #     """




    # async def search_batches() -> tuple[list[ShowBatch], int]:
    #     """
    #     Поиск книг с фильтрацией и пагинацией.

    #     Returns:
    #         tuple: (список книг, общее количество)
    #     """
       

    #     return

