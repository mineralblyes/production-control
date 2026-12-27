import asyncio

from minio.error import S3Error, ServerError
from redis.exceptions import RedisError
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, ProgrammingError
from urllib3.exceptions import HTTPError

from ..api.v1.schemas.batch import BatchExportRequest
from ..celery_app import celery_app, report_task_progress
from ..core.database import async_session_maker, dispose_engine
from ..data.repositories.batch_repository import BatchRepository
from ..domain.services.file_task_service import FileTaskService
from ..storage.minio_service import TEMPORARY_S3_ERRORS


async def _export(task, request: BatchExportRequest) -> dict[str, str | int]:
    def report_progress(current: int) -> None:
        report_task_progress(task, current, 100)

    try:
        async with async_session_maker() as session:
            return await FileTaskService(BatchRepository(session)).export_batches(
                request, task.request.id, report_progress
            )
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="export_batches",
    autoretry_for=(OSError, DBAPIError, RedisError, HTTPError, ServerError),
    dont_autoretry_for=(DataError, IntegrityError, ProgrammingError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def export_batches(self, data: dict) -> dict[str, str | int]:
    try:
        return asyncio.run(_export(self, BatchExportRequest.model_validate(data)))
    except S3Error as exc:
        if exc.code not in TEMPORARY_S3_ERRORS:
            raise
        raise self.retry(exc=exc, countdown=2**self.request.retries)
