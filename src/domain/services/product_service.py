from ...api.v1.schemas.product import ProductCreate, ProductCreateResponse, SkippedProduct
from ...core.cache import invalidate_batch_cache
from ...core.exceptions import AppException
from ...data.repositories.batch_repository import BatchRepository
from ...data.repositories.product_repository import ProductRepository


class ProductService:
    def __init__(self, batch_repository: BatchRepository, product_repository: ProductRepository):
        self.batch_repository = batch_repository
        self.product_repository = product_repository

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
