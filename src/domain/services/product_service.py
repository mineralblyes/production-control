from datetime import UTC, datetime

from ...api.v1.schemas.product import ProductCreate, ProductCreateResponse, ProductRead, SkippedProduct
from ...core.cache import invalidate_batch_cache
from ...core.exceptions import AppException
from ...data.repositories.batch_repository import BatchRepository
from ...data.repositories.product_repository import ProductRepository
from ...data.repositories.webhook_repository import WebhookRepository


class ProductService:
    def __init__(
        self,
        batch_repository: BatchRepository,
        product_repository: ProductRepository,
        webhook_repository: WebhookRepository,
    ):
        self.batch_repository = batch_repository
        self.product_repository = product_repository
        self.webhook_repository = webhook_repository

    async def create_products(self, data: ProductCreate) -> ProductCreateResponse:

        async with self.batch_repository.session.begin():

            batch = await self.batch_repository.find_for_update(data.batch_id)
            if batch is None:
                raise AppException("Партия не найдена", status_code=404, code="batch_not_found")
                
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
            event = "product_aggregated"
            delivery_ids = await self.webhook_repository.create_deliveries(event, {
                "event": event,
                "data": {**result.model_dump(mode="json"), "batch_id": batch_id},
                "timestamp": now.isoformat().replace("+00:00", "Z"),
            })

        await invalidate_batch_cache(batch_id, include_list=False)
        return result, delivery_ids
