import asyncio
from datetime import UTC, datetime, timedelta

from minio.error import S3Error, ServerError
from redis.exceptions import RedisError
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, ProgrammingError
from urllib3.exceptions import HTTPError

from ..celery_app import celery_app, report_task_progress
from ..core.cache import refresh_dashboard_cache
from ..core.config import settings
from ..core.database import async_session_maker, dispose_engine
from ..core.dependencies import get_batch_service
from ..data.repositories.batch_repository import BatchRepository
from ..domain.services.analytics_service import load_dashboard
from ..storage.minio_service import TEMPORARY_S3_ERRORS, MinioService
from .webhooks import enqueue_webhook_deliveries

async def _close_expired(task) -> dict[str, int]:
    def report_progress(current: int, total: int) -> None:
        report_task_progress(task, current, total)

    try:
        report_progress(0, 0)
        async with async_session_maker() as session:
            closed, delivery_ids = await get_batch_service(session).close_expired_batches(
                report_progress
            )
        await enqueue_webhook_deliveries(delivery_ids)
        return {"closed": closed}
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="auto_close_expired_batches",
    autoretry_for=(OSError, DBAPIError, RedisError),
    dont_autoretry_for=(DataError, IntegrityError, ProgrammingError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def auto_close_expired_batches(self) -> dict[str, int]:
    return asyncio.run(_close_expired(self))


@celery_app.task(
    bind=True,
    name="cleanup_old_files",
    autoretry_for=(OSError, RedisError, HTTPError, ServerError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def cleanup_old_files(self) -> dict[str, int]:
    buckets = settings.minio_buckets
    cutoff = datetime.now(UTC) - timedelta(days=30)
    storage = MinioService()
    deleted = 0
    try:
        report_task_progress(self, 0, len(buckets))
        for current, bucket in enumerate(buckets, 1):
            deleted += storage.delete_old_files(bucket, cutoff)
            report_task_progress(self, current, len(buckets))
    except S3Error as exc:
        if exc.code not in TEMPORARY_S3_ERRORS:
            raise
        raise self.retry(exc=exc, countdown=2**self.request.retries)
    return {"deleted": deleted}


async def _refresh_dashboard(task) -> dict[str, bool]:
    async def load() -> dict:
        async with async_session_maker() as session:
            return await load_dashboard(BatchRepository(session))

    try:
        report_task_progress(task, 0, 1)
        await refresh_dashboard_cache(load)
        return {"updated": True}
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="update_cached_statistics",
    autoretry_for=(OSError, DBAPIError, RedisError),
    dont_autoretry_for=(DataError, IntegrityError, ProgrammingError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def update_cached_statistics(self) -> dict[str, bool]:
    return asyncio.run(_refresh_dashboard(self))
