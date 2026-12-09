from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy.exc import DataError, IntegrityError

from ...api.v1.schemas.batch import (
    BatchCreate,
    BatchDetail,
    BatchImportError,
    BatchImportResult,
    BatchListItem,
    BatchListParams,
    BatchProductionStats,
    BatchStatistics,
    BatchTeamPerformance,
    BatchTimeline,
    BatchUpdate,
    ShowBatch,
    SkippedBatch,
)
from ...api.v1.schemas.common import PaginatedResponse
from ...api.v1.schemas.webhook import WebhookEvent
from ...core.cache import (
    cached,
    invalidate_batch_cache,
    invalidate_batch_list_cache,
    invalidate_batches_cache,
)
from ...core.exceptions import AppException
from ...data.models.batch import Batch
from ...data.repositories.batch_repository import BatchRepository
from ...data.repositories.work_center_repository import WorkCenterRepository
from ...tasks.webhooks import enqueue_webhook_deliveries
from .analytics_service import batch_elapsed_hours
from .webhook_service import WebhookService


def _batch_closed_data(
    batch: Batch,
    closed_at: datetime,
    total: int,
    aggregated: int,
) -> dict[str, object]:
    return {
        "id": batch.id,
        "batch_number": batch.batch_number,
        "closed_at": closed_at.isoformat().replace("+00:00", "Z"),
        "statistics": {
            "total_products": total,
            "aggregated": aggregated,
            "aggregation_rate": aggregated / total * 100 if total else 0.0,
        },
    }





class BatchService:

    def __init__(
        self,
        batch_repository: BatchRepository,
        work_center_repository: WorkCenterRepository,
        webhook_service: WebhookService,
    ):
        self.batch_repository = batch_repository
        self.work_center_repository = work_center_repository
        self.webhook_service = webhook_service




    async def create_batch(self, batches: list[BatchCreate]):
        async with self.batch_repository.session.begin():
            result, delivery_ids = await self._create_batches(batches)
        if result["created"]:
            await invalidate_batch_list_cache()
        await enqueue_webhook_deliveries(delivery_ids)
        return result





    async def _create_batches(self, batches: list[BatchCreate]):
        created = []
        skipped = []
        delivery_ids = []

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
                    skipped.append(
                        SkippedBatch(
                            batch_number=data.batch_number,
                            batch_date=data.batch_date,
                            reason="already_exists",
                        )
                    )
                    continue

                created_batch = ShowBatch.model_validate(
                    {
                        **data.model_dump(exclude={"work_center_name"}),
                        "id": batch.id,
                        "closed_at": batch.closed_at,
                        "work_center": {
                            "id": center.id,
                            "identifier": center.identifier,
                            "name": center.name,
                        },
                        "products": [],
                    }
                )
                created.append(created_batch)
                delivery_ids.extend(
                    await self.webhook_service.record_event(
                        "batch_created",
                        created_batch.model_dump(mode="json"),
                        occurred_at=datetime.now(UTC),
                    )
                )

        return {"created": created, "skipped": skipped}, delivery_ids





    async def import_batches(
        self,
        rows: list[tuple[int, dict]],
        task_id: str,
        report_progress: Callable[[int, int], None],
    ) -> tuple[dict, list[int]]:

        result = BatchImportResult(total=len(rows))
        delivery_ids = []
        
        async with self.batch_repository.session.begin():
            for current, (row_number, values) in enumerate(rows, 1):
                try:
                    data = BatchCreate.model_validate(values)
                except ValidationError as exc:
                    error = exc.errors()[0]
                    result.errors.append(
                        BatchImportError(
                            row=row_number,
                            error=f"{'.'.join(map(str, error['loc']))}: {error['msg']}",
                        )
                    )
                else:
                    try:
                        row_result, row_deliveries = await self._create_batches([data])
                    except DataError, IntegrityError:
                        result.errors.append(
                            BatchImportError(row=row_number, error="invalid_data")
                        )
                    else:
                        delivery_ids.extend(row_deliveries)
                        if row_result["created"]:
                            result.created += 1
                        else:
                            result.skipped += 1
                            result.errors.append(
                                BatchImportError(
                                    row=row_number, error="duplicate_batch"
                                )
                            )
                if current % 100 == 0 or current == len(rows):
                    report_progress(current, len(rows))
            delivery_ids.extend(
                await self.webhook_service.record_event(
                    "import_completed",
                    {"task_id": task_id, **result.model_dump(mode="json")},
                    occurred_at=datetime.now(UTC),
                )
            )
        if result.created:
            await invalidate_batch_list_cache()
        return result.model_dump(mode="json"), delivery_ids

    @cached(
        ttl=60,
        key_prefix="batches_list",
        response_model=PaginatedResponse[BatchListItem],
    )
    async def get_batches(
        self,
        filters: BatchListParams
        ) -> PaginatedResponse[BatchListItem]:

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





    @cached(ttl=300, key_prefix="batch_statistics", response_model=BatchStatistics)
    async def get_batch_statistics(self, batch_id: int) -> BatchStatistics:
        row = await self.batch_repository.find_statistics(batch_id)
        if row is None:
            raise AppException("Партия не найдена", status_code=404, code="batch_not_found")

        batch, total, aggregated = row
        now = datetime.now(UTC)
        duration = (batch.shift_end - batch.shift_start).total_seconds() / 3600
        elapsed = batch_elapsed_hours(batch, now)
        remaining = total - aggregated
        rate = aggregated * 100 / total if total else 0.0
        speed = aggregated / elapsed if elapsed else 0.0
        efficiency = rate * duration / elapsed if elapsed else 0.0

        estimated_completion_at = None
        if not batch.is_closed and remaining and speed:
            try:
                estimated_completion_at = now + timedelta(hours=remaining / speed)
            except OverflowError:
                pass

        return BatchStatistics(
            production_stats=BatchProductionStats(
                total=total,
                aggregated=aggregated,
                remaining=remaining,
                aggregation_rate=round(rate, 2),
            ),
            timeline=BatchTimeline(
                shift_duration_hours=round(duration, 2),
                elapsed_hours=round(elapsed, 2),
                units_per_hour=round(speed, 2),
                estimated_completion_at=estimated_completion_at,
            ),
            team_performance=BatchTeamPerformance(
                team=batch.team,
                average_units_per_hour=round(speed, 2),
                efficiency=round(efficiency, 2),
            ),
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
            events: list[tuple[WebhookEvent, dict[str, object]]] = []
            if closing:
                total = len(products)
                aggregated = sum(product.is_aggregated for product in products)
                events.append(("batch_closed", _batch_closed_data(batch, now, total, aggregated)))

            updated_fields = changes.keys() - {"is_closed", "closed_at"} if status_changed else changes.keys()
            if updated_fields:
                events.append(("batch_updated", {"id": batch.id, "changed_fields": sorted(updated_fields)}))

            for event, event_data in events:
                delivery_ids.extend(await self.webhook_service.record_event(
                    event,
                    event_data,
                    occurred_at=now,
                ))

        if changes:
            await invalidate_batch_cache(batch_id)
        await enqueue_webhook_deliveries(delivery_ids)
        return result

    async def close_expired_batches(
        self, report_progress: Callable[[int, int], None]
    ) -> tuple[int, list[int]]:
        now = datetime.now(UTC)
        delivery_ids = []
        async with self.batch_repository.session.begin():
            batches = await self.batch_repository.close_expired(now)
            batch_ids = [batch.id for batch in batches]
            total = len(batch_ids)
            report_progress(0, total)
            for start in range(0, total, 1000):
                counts = await self.batch_repository.count_products(batch_ids[start : start + 1000])
                for batch in batches[start : start + 1000]:
                    products, aggregated = counts.get(batch.id, (0, 0))
                    delivery_ids.extend(await self.webhook_service.record_event(
                        "batch_closed",
                        _batch_closed_data(batch, now, products, aggregated),
                        occurred_at=now,
                    ))
                report_progress(min(start + 1000, total), total)

        if batch_ids:
            await invalidate_batches_cache(batch_ids)
        return total, delivery_ids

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
