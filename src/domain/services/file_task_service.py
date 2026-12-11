import asyncio
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from kombu.exceptions import OperationalError
from minio.error import S3Error, ServerError
from urllib3.exceptions import HTTPError

from ...api.v1.schemas.batch import BatchExportRequest, BatchReportRequest
from ...api.v1.schemas.task import TaskAcceptedResponse
from ...core.config import settings
from ...core.exceptions import AppException
from ...data.repositories.batch_repository import BatchRepository
from ...storage.minio_service import MinioService
from ...utils.excel_generator import generate_csv_export, generate_excel_export


class FileTaskService:
    def __init__(self, repository: BatchRepository):
        self.repository = repository

    async def submit_export(self, data: BatchExportRequest) -> TaskAcceptedResponse:
        from ...tasks.exports import export_batches

        try:
            task = await asyncio.to_thread(
                export_batches.delay, data.model_dump(mode="json")
            )
        except (OperationalError, OSError) as exc:
            raise AppException(
                "Очередь задач недоступна", 503, "task_queue_unavailable"
            ) from exc
        return TaskAcceptedResponse(task_id=task.id)

    async def export_batches(
        self,
        data: BatchExportRequest,
        task_id: str,
        report_progress: Callable[[int], None],
    ) -> dict[str, str | int]:
        report_progress(0)
        filters = data.filters
        async with self.repository.session.begin():
            batches, total = await self.repository.find_by_filters(
                is_closed=filters.is_closed,
                batch_date_from=filters.date_from,
                batch_date_to=filters.date_to,
                limit=None,
            )

        def rows() -> Iterator[tuple[object, ...]]:
            yield (
                "ID", "Номер партии", "Дата партии", "Закрыта", "Дата закрытия",
                "Рабочий центр", "Код рабочего центра", "Смена", "Бригада",
                "Номенклатура", "Код ЕКН", "Задание на смену", "Начало смены",
                "Окончание смены",
            )
            for batch, center in batches:
                yield (
                    batch.id, batch.batch_number, batch.batch_date.isoformat(),
                    "да" if batch.is_closed else "нет",
                    batch.closed_at.isoformat() if batch.closed_at else "",
                    center.name, center.identifier, batch.shift, batch.team,
                    batch.nomenclature, batch.ekn_code, batch.task_description,
                    batch.shift_start.isoformat(), batch.shift_end.isoformat(),
                )

        report_progress(40)
        if data.format == "excel":
            extension = "xlsx"
            content = generate_excel_export(rows())
        else:
            extension = "csv"
            content = generate_csv_export(rows())

        report_progress(75)
        storage = MinioService()
        name = f"batches-{task_id}.{extension}"
        bucket = settings.minio_bucket_exports
        await asyncio.to_thread(storage.upload, bucket, name, content)
        return {**storage.download_link(bucket, name), "total": total}

    async def submit_report(
        self, batch_id: int, data: BatchReportRequest
    ) -> TaskAcceptedResponse:
        from ...tasks.reports import generate_batch_report

        async with self.repository.session.begin():
            batch = await self.repository.find_for_update(batch_id)
            if batch is None:
                raise AppException("Партия не найдена", 404, "batch_not_found")
        try:
            task = await asyncio.to_thread(
                generate_batch_report.delay, batch_id, data.format, data.email
            )
        except (OperationalError, OSError) as exc:
            raise AppException(
                "Очередь задач недоступна", 503, "task_queue_unavailable"
            ) from exc
        return TaskAcceptedResponse(task_id=task.id)

    async def submit_import(self, file: UploadFile) -> TaskAcceptedResponse:
        from ...tasks.imports import import_batches

        extension = Path(file.filename or "").suffix.lower()
        if extension not in {".xlsx", ".csv"}:
            raise AppException("Допустимы только XLSX и CSV", 422, "invalid_file_type")
        try:
            content = await file.read(10 * 1024 * 1024 + 1)
        finally:
            await file.close()
        if len(content) > 10 * 1024 * 1024:
            raise AppException("Файл превышает 10 МБ", 413, "file_too_large")
        if not content:
            raise AppException("Файл пуст", 422, "empty_file")
        name = f"{uuid4()}{extension}"
        try:
            await asyncio.to_thread(
                MinioService().upload, settings.minio_bucket_imports, name, content
            )
        except (S3Error, ServerError, HTTPError, OSError) as exc:
            raise AppException(
                "Хранилище файлов недоступно", 503, "storage_unavailable"
            ) from exc
        try:
            task = await asyncio.to_thread(import_batches.delay, name)
        except (OperationalError, OSError) as exc:
            raise AppException(
                "Очередь задач недоступна", 503, "task_queue_unavailable"
            ) from exc
        return TaskAcceptedResponse(task_id=task.id)
