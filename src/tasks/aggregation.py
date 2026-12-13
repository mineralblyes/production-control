import asyncio

from redis.exceptions import RedisError
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, ProgrammingError

from ..celery_app import celery_app, report_task_progress
from ..core.database import async_session_maker, dispose_engine
from ..core.dependencies import get_product_service
from .webhooks import enqueue_webhook_deliveries


async def _aggregate(
    task,
    batch_id: int,
    codes: list[str],
) -> dict:
    def report_progress(current: int, total: int) -> None:
        report_task_progress(task, current, total)

    try:
        async with async_session_maker() as session:
            result, delivery_ids = await get_product_service(session).aggregate_many(
                batch_id, codes, report_progress
            )
        await enqueue_webhook_deliveries(delivery_ids)
        return result.model_dump(mode="json")
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="aggregate_products",
    autoretry_for=(OSError, DBAPIError, RedisError),
    dont_autoretry_for=(DataError, IntegrityError, ProgrammingError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def aggregate_products(
    self,
    batch_id: int,
    codes: list[str],
) -> dict:
    return asyncio.run(_aggregate(self, batch_id, codes))
