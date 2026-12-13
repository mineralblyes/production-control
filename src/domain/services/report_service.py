import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

from ...core.config import settings
from ...core.exceptions import AppException
from ...data.repositories.batch_repository import BatchRepository
from ...storage.minio_service import MinioService
from ...utils.excel_generator import generate_excel_report
from ...utils.pdf_generator import generate_pdf_report
from .analytics_service import batch_elapsed_hours
from .webhook_service import WebhookService


class ReportService:
    def __init__(
        self,
        repository: BatchRepository,
        webhooks: WebhookService,
        storage: MinioService,
    ):
        self.repository = repository
        self.webhooks = webhooks
        self.storage = storage

    async def generate(
        self,
        batch_id: int,
        format: str,
        task_id: str,
        report_progress: Callable[[int], None],
    ) -> tuple[dict, list[int]]:
        report_progress(0)
        async with self.repository.session.begin():
            details = await self.repository.find_details(batch_id)
            if details is None:
                raise AppException("Партия не найдена", 404, "batch_not_found")
            batch, center, products = details
            now = datetime.now(UTC)
            total = len(products)
            aggregated = sum(product.is_aggregated for product in products)
            elapsed = batch_elapsed_hours(batch, now)
            data = {
                "batch": [
                    ("Номер", batch.batch_number),
                    ("Дата", batch.batch_date.isoformat()),
                    ("Статус", "Закрыта" if batch.is_closed else "Открыта"),
                    ("Рабочий центр", f"{center.identifier} — {center.name}"),
                    ("Смена", batch.shift),
                    ("Бригада", batch.team),
                    ("Номенклатура", batch.nomenclature),
                    ("Начало смены (UTC)", batch.shift_start.isoformat()),
                    ("Окончание смены (UTC)", batch.shift_end.isoformat()),
                ],
                "products": [
                    (
                        p.id,
                        p.unique_code,
                        "да" if p.is_aggregated else "нет",
                        p.aggregated_at.isoformat() if p.aggregated_at else "",
                    )
                    for p in products
                ],
                "statistics": [
                    ("Всего", total),
                    ("Агрегировано", aggregated),
                    ("Осталось", total - aggregated),
                    (
                        "Процент выполнения",
                        round(aggregated * 100 / total, 2) if total else 0.0,
                    ),
                    (
                        "Средняя скорость (ед./час)",
                        round(aggregated / elapsed, 2) if elapsed else 0.0,
                    ),
                ],
                "shift_start": batch.shift_start,
                "shift_end": batch.shift_end,
                "aggregation_times": [
                    p.aggregated_at
                    for p in products
                    if p.is_aggregated and p.aggregated_at
                ],
            }
        report_progress(25)
        if format == "excel":
            content = generate_excel_report(data)
            extension = "xlsx"
        elif format == "pdf":
            content = generate_pdf_report(data)
            extension = "pdf"
        else:
            raise ValueError("Неизвестный формат отчёта")
        report_progress(60)
        filename = f"batch-{batch_id}-{task_id}.{extension}"
        bucket = settings.minio_bucket_reports
        await asyncio.to_thread(self.storage.upload, bucket, filename, content)
        result = {
            **self.storage.download_link(bucket, filename),
            "filename": filename,
            "size": len(content),
        }
        report_progress(90)
        async with self.repository.session.begin():
            delivery_ids = await self.webhooks.record_event(
                "report_generated",
                {"batch_id": batch_id, "task_id": task_id, **result},
                occurred_at=datetime.now(UTC),
            )
        return result, delivery_ids
