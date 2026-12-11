import csv
from datetime import UTC, date, datetime
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import UploadFile
from openpyxl import load_workbook

from src.api.v1.schemas.batch import BatchExportRequest, BatchReportRequest
from src.core.config import settings
from src.core.exceptions import AppException
from src.data.repositories.batch_repository import BatchRepository
from src.domain.services import file_task_service
from src.domain.services.file_task_service import FileTaskService
from src.tasks.exports import export_batches
from src.tasks.imports import import_batches
from src.tasks.reports import generate_batch_report


@pytest.fixture
def repository():
    repository = Mock(spec=BatchRepository)
    repository.session = MagicMock()
    return repository


@pytest.fixture
def storage(monkeypatch):
    storage = Mock()
    storage.download_link.return_value = {"url": "https://storage.example.test/file"}
    monkeypatch.setattr(file_task_service, "MinioService", lambda: storage)
    return storage


@pytest.mark.asyncio
async def test_submit_import_uploads_file_and_enqueues_its_storage_key(
    monkeypatch,
    storage,
    repository,
):
    delay = Mock(return_value=SimpleNamespace(id="import-123"))
    monkeypatch.setattr(import_batches, "delay", delay)
    content = b"batch_number\n123\n"
    file = UploadFile(BytesIO(content), filename="batches.CSV")

    result = await FileTaskService(repository).submit_import(file)

    assert result.model_dump() == {"task_id": "import-123", "status": "PENDING"}
    bucket, storage_key, uploaded = storage.upload.call_args.args
    assert (bucket, uploaded) == (settings.minio_bucket_imports, content)
    assert storage_key.endswith(".csv")
    delay.assert_called_once_with(storage_key)
    assert file.file.closed


@pytest.mark.parametrize(
    ("filename", "size", "status", "code"),
    [
        ("batches.txt", 4, 422, "invalid_file_type"),
        ("batches.csv", 0, 422, "empty_file"),
        ("batches.xlsx", 10 * 1024 * 1024 + 1, 413, "file_too_large"),
    ],
    ids=["invalid-extension", "empty", "over-10-mib"],
)
@pytest.mark.asyncio
async def test_submit_import_rejects_invalid_uploads(
    monkeypatch,
    storage,
    repository,
    filename,
    size,
    status,
    code,
):
    delay = Mock()
    monkeypatch.setattr(import_batches, "delay", delay)
    with BytesIO(b"x" * size) as buffer, pytest.raises(AppException) as error:
        await FileTaskService(repository).submit_import(
            UploadFile(buffer, filename=filename)
        )

    assert (error.value.status_code, error.value.code) == (status, code)
    storage.upload.assert_not_called()
    delay.assert_not_called()


@pytest.mark.asyncio
async def test_submit_import_skips_queue_when_storage_is_unavailable(
    monkeypatch,
    storage,
    repository,
):
    storage.upload.side_effect = OSError("offline")
    delay = Mock()
    monkeypatch.setattr(import_batches, "delay", delay)

    with pytest.raises(AppException) as error:
        await FileTaskService(repository).submit_import(
            UploadFile(BytesIO(b"data"), filename="batches.csv")
        )

    assert (error.value.status_code, error.value.code) == (503, "storage_unavailable")
    delay.assert_not_called()


@pytest.mark.asyncio
async def test_submit_export_serializes_filters_for_the_queue(monkeypatch, repository):
    delay = Mock(return_value=SimpleNamespace(id="export-123"))
    monkeypatch.setattr(export_batches, "delay", delay)
    data = BatchExportRequest.model_validate(
        {
            "format": "csv",
            "filters": {"is_closed": False, "date_from": "2024-01-01"},
        }
    )

    result = await FileTaskService(repository).submit_export(data)

    assert result.model_dump() == {"task_id": "export-123", "status": "PENDING"}
    delay.assert_called_once_with(
        {
            "format": "csv",
            "filters": {"is_closed": False, "date_from": "2024-01-01", "date_to": None},
        }
    )


@pytest.mark.asyncio
async def test_submit_export_reports_an_unavailable_queue(monkeypatch, repository):
    monkeypatch.setattr(export_batches, "delay", Mock(side_effect=OSError("offline")))

    with pytest.raises(AppException) as error:
        await FileTaskService(repository).submit_export(
            BatchExportRequest(format="csv")
        )

    assert (error.value.status_code, error.value.code) == (
        503,
        "task_queue_unavailable",
    )


@pytest.mark.parametrize(("format", "extension"), [("csv", "csv"), ("excel", "xlsx")])
@pytest.mark.asyncio
async def test_export_writes_the_filtered_batches_to_storage(
    repository,
    storage,
    format,
    extension,
):
    batch = SimpleNamespace(
        id=1,
        batch_number=2345,
        batch_date=date(2024, 1, 1),
        is_closed=False,
        closed_at=None,
        shift="1",
        team="A",
        nomenclature="Boxes",
        ekn_code="BOX",
        task_description="Pack",
        shift_start=datetime(2024, 1, 1, 8, tzinfo=UTC),
        shift_end=datetime(2024, 1, 1, 16, tzinfo=UTC),
    )
    repository.find_by_filters.return_value = (
        [(batch, SimpleNamespace(identifier="WC1", name="Packaging"))],
        1,
    )
    data = BatchExportRequest.model_validate(
        {
            "format": format,
            "filters": {"is_closed": False, "date_from": "2024-01-01"},
        }
    )
    progress = Mock()

    result = await FileTaskService(repository).export_batches(
        data, "export-123", progress
    )

    repository.find_by_filters.assert_awaited_once_with(
        is_closed=False,
        batch_date_from=date(2024, 1, 1),
        batch_date_to=None,
        limit=None,
    )
    bucket, filename, content = storage.upload.call_args.args
    assert (bucket, filename) == (
        settings.minio_bucket_exports,
        f"batches-export-123.{extension}",
    )
    assert result == {"url": "https://storage.example.test/file", "total": 1}
    assert [call.args[0] for call in progress.call_args_list] == [0, 40, 75]
    if format == "csv":
        rows = list(csv.reader(StringIO(content.decode("utf-8-sig"))))
        assert rows[0][:4] == ["ID", "Номер партии", "Дата партии", "Закрыта"]
        assert rows[1][:4] == ["1", "2345", "2024-01-01", "нет"]
    else:
        workbook = load_workbook(BytesIO(content), read_only=True)
        try:
            rows = list(workbook["Партии"].values)
            assert rows[0][:4] == ("ID", "Номер партии", "Дата партии", "Закрыта")
            assert rows[1][:4] == (1, 2345, "2024-01-01", "нет")
        finally:
            workbook.close()


@pytest.mark.parametrize("batch_exists", [True, False], ids=["present", "missing"])
@pytest.mark.asyncio
async def test_submit_report_enqueues_only_an_existing_batch(
    monkeypatch,
    repository,
    batch_exists,
):
    repository.find_for_update.return_value = (
        SimpleNamespace(id=1) if batch_exists else None
    )
    delay = Mock(return_value=SimpleNamespace(id="report-123"))
    monkeypatch.setattr(generate_batch_report, "delay", delay)
    service = FileTaskService(repository)
    request = BatchReportRequest(format="pdf")

    if batch_exists:
        result = await service.submit_report(1, request)

        assert result.model_dump() == {"task_id": "report-123", "status": "PENDING"}
        delay.assert_called_once_with(1, "pdf", None)
    else:
        with pytest.raises(AppException) as error:
            await service.submit_report(1, request)

        assert (error.value.status_code, error.value.code) == (404, "batch_not_found")
        delay.assert_not_called()
