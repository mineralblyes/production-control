from datetime import UTC, date, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from openpyxl import load_workbook

from src.core.config import settings
from src.core.exceptions import AppException
from src.data.repositories.batch_repository import BatchRepository
from src.domain.services.report_service import ReportService
from src.domain.services.webhook_service import WebhookService


@pytest.fixture
def repository():
    batch = SimpleNamespace(
        id=1,
        batch_number=2345,
        batch_date=date(2024, 1, 1),
        is_closed=True,
        shift="1",
        team="A",
        nomenclature="Boxes",
        shift_start=datetime(2024, 1, 1, 8, tzinfo=UTC),
        shift_end=datetime(2024, 1, 1, 12, tzinfo=UTC),
    )
    center = SimpleNamespace(identifier="WC1", name="Packaging")
    products = [
        SimpleNamespace(
            id=1,
            unique_code="BOX001",
            is_aggregated=True,
            aggregated_at=datetime(2024, 1, 1, 9, tzinfo=UTC),
        ),
        SimpleNamespace(
            id=2, unique_code="BOX002", is_aggregated=False, aggregated_at=None
        ),
    ]
    repository = Mock(spec=BatchRepository)
    repository.session = MagicMock()
    repository.find_details.return_value = batch, center, products
    return repository


@pytest.mark.parametrize(
    ("format", "extension", "email"),
    [("excel", "xlsx", None), ("pdf", "pdf", "operator@example.com")],
)
@pytest.mark.asyncio
async def test_generate_uploads_report_and_records_the_result(
    repository,
    format,
    extension,
    email,
):
    storage = Mock()
    storage.download_link.return_value = {
        "url": "https://storage.example.test/report",
        "expires_in": 604800,
        "expires_at": "2024-01-08T12:00:00Z",
    }
    webhooks = Mock(spec=WebhookService)
    webhooks.record_event.return_value = [11]
    progress = Mock()

    result, deliveries = await ReportService(repository, webhooks, storage).generate(
        1, format, email, "report-123", progress
    )

    repository.find_details.assert_awaited_once_with(1)
    bucket, filename, content = storage.upload.call_args.args
    assert (bucket, filename) == (
        settings.minio_bucket_reports,
        f"batch-1-report-123.{extension}",
    )
    storage.download_link.assert_called_once_with(bucket, filename)
    assert result["filename"] == filename
    assert result["size"] == len(content)
    assert result["url"] == "https://storage.example.test/report"
    assert result["expires_in"] == 604800
    assert result["expires_at"] == "2024-01-08T12:00:00Z"
    assert deliveries == [11]
    assert [call.args[0] for call in progress.call_args_list] == [0, 25, 60, 90]
    event, payload = webhooks.record_event.await_args.args
    assert event == "report_generated"
    assert payload == {"batch_id": 1, "task_id": "report-123", **result}
    if format == "excel":
        workbook = load_workbook(BytesIO(content), read_only=True)
        try:
            assert workbook.sheetnames == ["Партия", "Продукция", "Статистика"]
            batch_values = list(workbook["Партия"].values)
            assert ("Номер", 2345) in batch_values
            products = list(workbook["Продукция"].values)
            assert products[1] == (1, "BOX001", "да", "2024-01-01T09:00:00+00:00")
            assert products[2][:3] == (2, "BOX002", "нет")
            statistic_values = list(workbook["Статистика"].values)
            assert {name: value for name, value in statistic_values[1:]} == {
                "Всего": 2,
                "Агрегировано": 1,
                "Осталось": 1,
                "Процент выполнения": 50,
                "Средняя скорость (ед./час)": 0.25,
            }
        finally:
            workbook.close()
    else:
        assert content.startswith(b"%PDF-")
        assert content.rstrip().endswith(b"%%EOF")
        assert result["email_status"].startswith("Заглушка:")


@pytest.mark.asyncio
async def test_generate_reports_missing_batch_without_upload_or_event(repository):
    repository.find_details.return_value = None
    storage = Mock()
    webhooks = Mock(spec=WebhookService)

    with pytest.raises(AppException) as error:
        await ReportService(repository, webhooks, storage).generate(
            99, "excel", None, "report-123", Mock()
        )

    assert (error.value.status_code, error.value.code) == (404, "batch_not_found")
    storage.upload.assert_not_called()
    webhooks.record_event.assert_not_awaited()
