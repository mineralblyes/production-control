import asyncio
import logging
from datetime import UTC, datetime

from ...api.v1.schemas.batch import BatchCreate, BatchDetail, BatchListItem, BatchListParams, BatchUpdate, ShowBatch, SkippedBatch
from ...api.v1.schemas.pagination import PaginatedResponse
from ...core.cache import cached, invalidate_batch_cache, invalidate_batch_list_cache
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

        if created:
            await invalidate_batch_list_cache()
        await self._enqueue_deliveries(delivery_ids)
        return {"created": created, "skipped": skipped}







    @cached(ttl=60, key_prefix="batches_list", response_model=PaginatedResponse[BatchListItem])
    async def get_batches(self, filters: BatchListParams) -> PaginatedResponse[BatchListItem]:
        rows, total = await self.batch_repository.find_by_filters(
            is_closed=filters.is_closed,
            batch_number=filters.batch_number,
            batch_date=filters.batch_date,
            batch_date_from=filters.date_from,
            batch_date_to=filters.date_to,
            work_center_identifier=filters.work_center_identifier,
            shift=filters.shift,
            offset=filters.offset,
            limit=filters.limit,
        )
        items = [
            BatchListItem.model_validate(
                {**vars(batch), "work_center": center, "work_center_identifier": center.identifier},
                from_attributes=True,
            )
            for batch, center in rows
        ]
        return PaginatedResponse[BatchListItem](items=items, total=total, offset=filters.offset, limit=filters.limit)

    @cached(ttl=600, key_prefix="batch_detail", response_model=BatchDetail)
    async def get_batch(self, batch_id: int) -> BatchDetail:
        details = await self.batch_repository.find_details(batch_id)
        if details is None:
            raise AppException("Партия не найдена", status_code=404, code="batch_not_found")

        batch, work_center, products = details
        return BatchDetail.model_validate(
            {**vars(batch), "work_center": work_center, "products": products},
            from_attributes=True,
        )





    async def update_batch(self, batch_id: int, data: BatchUpdate) -> BatchDetail:
        delivery_ids = []
        async with self.batch_repository.session.begin():
            details = await self.batch_repository.find_details(batch_id, for_update=True)
            if details is None:
                raise AppException("Партия не найдена", status_code=404, code="batch_not_found")

            batch, work_center, products = details
            values = data.model_dump(exclude_unset=True)
            identifier = values.pop("work_center_identifier", None)
            center_id = values.get("work_center_id")

            if identifier is not None:
                work_center = await self.work_center_repository.find_work_center_by_identifier(identifier)
            elif center_id is not None:
                work_center = await self.work_center_repository.find_by_id(center_id)

            if work_center is None:
                raise AppException("Рабочий центр не найден", status_code=404, code="work_center_not_found")
                
            if identifier is not None:
                values["work_center_id"] = work_center.id

            if values.get("shift_end", batch.shift_end) <= values.get("shift_start", batch.shift_start):
                raise AppException("shift_end должен быть позже shift_start", status_code=422, code="validation_error")

            now = datetime.now(UTC)
            status_changed = values.get("is_closed", batch.is_closed) != batch.is_closed
            closing = status_changed and values["is_closed"]
            if status_changed:
                values["closed_at"] = now if closing else None

            changes = {field: value for field, value in values.items() if getattr(batch, field) != value}
            for field, value in changes.items():
                setattr(batch, field, value)

            result = BatchDetail.model_validate(
                {**vars(batch), "work_center": work_center, "products": products},
                from_attributes=True,
            )
            events: list[tuple[str, dict[str, object]]] = []
            timestamp = now.isoformat().replace("+00:00", "Z")
            if closing:
                total = len(products)
                aggregated = sum(product.is_aggregated for product in products)
                events.append(("batch_closed", {
                    "id": batch.id,
                    "batch_number": batch.batch_number,
                    "closed_at": timestamp,
                    "statistics": {
                        "total_products": total,
                        "aggregated": aggregated,
                        "aggregation_rate": aggregated / total * 100 if total else 0.0,
                    },
                }))

            updated_fields = changes.keys() - {"is_closed", "closed_at"} if status_changed else changes.keys()
            if updated_fields:
                events.append(("batch_updated", {"id": batch.id, "changed_fields": sorted(updated_fields)}))

            for event, event_data in events:
                delivery_ids.extend(await self.webhook_repository.create_deliveries(event, {
                    "event": event,
                    "data": event_data,
                    "timestamp": timestamp,
                }))

        if changes:
            await invalidate_batch_cache(batch_id)
        await self._enqueue_deliveries(delivery_ids)
        return result

    @staticmethod
    async def _enqueue_deliveries(delivery_ids: list[int]) -> None:
        for delivery_id in delivery_ids:
            try:
                await asyncio.to_thread(send_webhook_delivery.delay, delivery_id)
            except Exception:
                logger.exception("Не удалось поставить webhook-доставку %s в очередь", delivery_id)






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

