import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from kombu.exceptions import OperationalError

from ...api.v1.schemas.product import (
    AggregationError,
    AggregationResult,
    ProductCreate,
    ProductCreateResponse,
    ProductRead,
    SkippedProduct,
)
from ...api.v1.schemas.task import TaskAcceptedResponse
from ...core.cache import invalidate_batch_cache
from ...core.exceptions import AppException
from ...data.repositories.batch_repository import BatchRepository
from ...data.repositories.product_repository import ProductRepository
from .webhook_service import WebhookService




class ProductService:
    def __init__(
        self,
        batch_repository: BatchRepository,
        product_repository: ProductRepository,
        webhook_service: WebhookService,
    ):
        self.batch_repository = batch_repository
        self.product_repository = product_repository
        self.webhook_service = webhook_service

    async def submit_aggregation(
        self, batch_id: int, codes: list[str]
    ) -> TaskAcceptedResponse:
        from ...tasks.aggregation import aggregate_products

        async with self.batch_repository.session.begin():
            await self._get_open_batch(batch_id)
        try:
            task = await asyncio.to_thread(aggregate_products.delay, batch_id, codes)
        except (OperationalError, OSError) as exc:
            raise AppException(
                "Очередь задач недоступна", 503, "task_queue_unavailable"
            ) from exc
        return TaskAcceptedResponse(task_id=task.id)



    async def _get_open_batch(self, batch_id: int):
        batch = await self.batch_repository.find_for_update(batch_id)
        if batch is None:
            raise AppException("Партия не найдена", 404, "batch_not_found")
        if batch.is_closed:
            raise AppException("Партия закрыта", 409, "batch_closed")
        return batch



    async def aggregate_many(
        self,
        batch_id: int,
        codes: list[str],
        report_progress: Callable[[int, int], None],
    ) -> tuple[AggregationResult, list[int]]:
        errors = []
        delivery_ids = []
        aggregated = 0
        async with self.batch_repository.session.begin():
            # Одна транзакция: повтор после временного сбоя не видит частичную агрегацию.
            await self._get_open_batch(batch_id)
            report_progress(0, len(codes))
            for offset in range(0, len(codes), 100):
                chunk = codes[offset : offset + 100]
                products = {
                    product.unique_code: product
                    for product in await self.product_repository.find_by_codes(chunk)
                }
                eligible = set()
                for code in chunk:
                    product = products.get(code)
                    reason: Literal[
                        "product_not_found", "wrong_batch", "already_aggregated"
                    ]
                    if product is None:
                        reason = "product_not_found"
                    elif product.batch_id != batch_id:
                        reason = "wrong_batch"
                    elif product.is_aggregated or code in eligible:
                        reason = "already_aggregated"
                    else:
                        eligible.add(code)
                        continue
                    errors.append(AggregationError(code=code, reason=reason))
                if eligible:
                    now = datetime.now(UTC)
                    updated = await self.product_repository.aggregate_codes(
                        batch_id, sorted(eligible), now
                    )
                    aggregated += len(updated)
                    for product in updated:
                        delivery_ids.extend(
                            await self.webhook_service.record_event(
                                "product_aggregated",
                                {
                                    **ProductRead.model_validate(
                                        product, from_attributes=True
                                    ).model_dump(mode="json"),
                                    "batch_id": batch_id,
                                },
                                occurred_at=now,
                            )
                        )
                report_progress(min(offset + 100, len(codes)), len(codes))
        if aggregated:
            await invalidate_batch_cache(batch_id, include_list=False)
        return (
            AggregationResult(
                total=len(codes),
                aggregated=aggregated,
                failed=len(errors),
                errors=errors,
            ),
            delivery_ids,
        )

    async def create_products(self, data: ProductCreate) -> ProductCreateResponse:

        async with self.batch_repository.session.begin():

            batch = await self.batch_repository.find_for_update(data.batch_id)
            if batch is None:
                raise AppException(
                    "Партия не найдена", status_code=404, code="batch_not_found"
                )

            if batch.is_closed:
                raise AppException("Партия закрыта", status_code=409, code="batch_closed")

            inserted = await self.product_repository.create_missing(data.batch_id, data.unique_codes)

        created = len(inserted)
        if created:
            await invalidate_batch_cache(data.batch_id)

        skipped = []
        for code in data.unique_codes:
            if code in inserted:
                inserted.remove(code)
            else:
                skipped.append(SkippedProduct(code=code))
        return ProductCreateResponse(created=created, skipped=skipped)

    async def aggregate_product(self, batch_id: int, unique_code: str) -> tuple[ProductRead, list[int]]:
        async with self.batch_repository.session.begin():
            batch = await self.batch_repository.find_for_update(batch_id)
            if batch is None:
                raise AppException("Партия не найдена", status_code=404, code="batch_not_found")
            if batch.is_closed:
                raise AppException("Партия закрыта", status_code=409, code="batch_closed")

            product = await self.product_repository.find_by_code(unique_code)
            if product is None:
                raise AppException("Продукция не найдена", status_code=404, code="product_not_found")
            if product.batch_id != batch_id:
                raise AppException("Продукция принадлежит другой партии", status_code=409, code="wrong_batch")
            if product.is_aggregated:
                aggregated_at = product.aggregated_at
                raise AppException(
                    "Продукция уже агрегирована",
                    status_code=409,
                    code="already_aggregated",
                    extra={"aggregated_at": aggregated_at.isoformat().replace("+00:00", "Z") if aggregated_at else None},
                )

            now = datetime.now(UTC)
            product.is_aggregated = True
            product.aggregated_at = now
            result = ProductRead.model_validate(product, from_attributes=True)
            delivery_ids = await self.webhook_service.record_event(
                "product_aggregated",
                {**result.model_dump(mode="json"), "batch_id": batch_id},
                occurred_at=now,
            )

        await invalidate_batch_cache(batch_id, include_list=False)
        return result, delivery_ids
