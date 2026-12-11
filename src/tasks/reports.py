import asyncio

from minio.error import S3Error, ServerError
from redis.exceptions import RedisError
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, ProgrammingError
from urllib3.exceptions import HTTPError

from ..celery_app import celery_app, report_task_progress
from ..core.database import async_session_maker, dispose_engine
from ..core.dependencies import get_webhook_service
from ..data.repositories.batch_repository import BatchRepository
from ..domain.services.report_service import ReportService
from ..storage.minio_service import MinioService
from .webhooks import enqueue_webhook_deliveries


async def _generate(
    task,
    batch_id: int,
    format: str,
    email: str | None,
) -> dict:
    def report_progress(progress: int) -> None:
        report_task_progress(task, progress, 100)

    try:
        async with async_session_maker() as session:
            service = ReportService(
                BatchRepository(session), get_webhook_service(session), MinioService()
            )
            result, delivery_ids = await service.generate(
                batch_id, format, email, task.request.id, report_progress
            )
        await enqueue_webhook_deliveries(delivery_ids)
        return result
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="generate_batch_report",
    autoretry_for=(OSError, DBAPIError, RedisError, HTTPError, ServerError),
    dont_autoretry_for=(DataError, IntegrityError, ProgrammingError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def generate_batch_report(
    self,
    batch_id: int,
    format: str,
    email: str | None = None,
) -> dict:
    try:
        return asyncio.run(_generate(self, batch_id, format, email))
    except S3Error as exc:
        if exc.code not in {
            "InternalError",
            "SlowDown",
            "ServiceUnavailable",
            "RequestTimeout",
        }:
            raise
        raise self.retry(exc=exc, countdown=2**self.request.retries)
