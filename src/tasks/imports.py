import asyncio
from pathlib import Path

from minio.error import S3Error, ServerError
from redis.exceptions import RedisError
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, ProgrammingError
from urllib3.exceptions import HTTPError

from ..celery_app import celery_app, report_task_progress
from ..core.config import settings
from ..core.database import async_session_maker, dispose_engine
from ..core.dependencies import get_batch_service
from ..storage.minio_service import MinioService
from ..utils.excel_parser import parse_batch_import
from .webhooks import enqueue_webhook_deliveries


async def _import(task, name: str) -> dict:
    def report_progress(current: int, total: int) -> None:
        report_task_progress(task, current, total)

    try:
        report_progress(0, 0)
        content = await asyncio.to_thread(
            MinioService().download, settings.minio_bucket_imports, name
        )
        rows = parse_batch_import(content, Path(name).suffix)
        report_progress(0, len(rows))
        async with async_session_maker() as session:
            result, delivery_ids = await get_batch_service(session).import_batches(
                rows, task.request.id, report_progress
            )
        await enqueue_webhook_deliveries(delivery_ids)
        return result
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="import_batches",
    autoretry_for=(OSError, DBAPIError, RedisError, HTTPError, ServerError),
    dont_autoretry_for=(DataError, IntegrityError, ProgrammingError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def import_batches(self, name: str) -> dict:
    try:
        return asyncio.run(_import(self, name))
    except S3Error as exc:
        if exc.code not in {
            "InternalError",
            "SlowDown",
            "ServiceUnavailable",
            "RequestTimeout",
        }:
            raise
        raise self.retry(exc=exc, countdown=2**self.request.retries)
