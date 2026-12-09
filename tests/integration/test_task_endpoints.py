from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from src.core.config import settings
from src.core.dependencies import get_file_task_service, get_product_service
from src.data.repositories.product_repository import ProductRepository
from src.domain.services import task_service
from src.domain.services.file_task_service import FileTaskService
from src.domain.services.product_service import ProductService
from src.domain.services.webhook_service import WebhookService
from src.storage.minio_service import MinioService
from src.tasks.aggregation import aggregate_products
from src.tasks.exports import export_batches
from src.tasks.imports import import_batches
from src.tasks.reports import generate_batch_report

pytestmark = pytest.mark.asyncio

BATCHES = "/api/v1/batches"
TASKS = "/api/v1/tasks"


@pytest.fixture
def file_service(
    app,
    monkeypatch,
    batch_repository,
):
    service = FileTaskService(batch_repository)
    monkeypatch.setitem(
        app.dependency_overrides, get_file_task_service, lambda: service
    )
    return service


@pytest.fixture
def product_service(
    app,
    monkeypatch,
    batch_repository,
    webhook_repository,
):
    service = ProductService(
        batch_repository,
        Mock(spec=ProductRepository),
        WebhookService(webhook_repository),
    )
    monkeypatch.setitem(app.dependency_overrides, get_product_service, lambda: service)
    return service


@pytest.fixture
def task_backend(monkeypatch):
    backend = Mock()
    monkeypatch.setattr(task_service, "celery_app", SimpleNamespace(backend=backend))
    return backend


@pytest.mark.parametrize(
    ("status", "result", "expected"),
    [
        ("PENDING", None, None),
        (
            "PROGRESS",
            {"current": 45, "total": 100, "progress": 45},
            {"current": 45, "total": 100, "progress": 45},
        ),
        ("SUCCESS", {"created": 5}, {"created": 5}),
        (
            "FAILURE",
            ValueError("Не удалось обработать файл"),
            "Не удалось обработать файл",
        ),
    ],
)
async def test_read_task_status(
    client,
    task_backend,
    status,
    result,
    expected,
):
    task_backend.get_task_meta.return_value = {"status": status, "result": result}

    response = await client.get(f"{TASKS}/task-123")

    assert response.status_code == 200
    assert response.json() == {
        "task_id": "task-123",
        "status": status,
        "result": expected,
    }
    task_backend.get_task_meta.assert_called_once_with("task-123")


async def test_read_task_status_when_result_backend_unavailable(client, task_backend):
    task_backend.get_task_meta.side_effect = RedisConnectionError("offline")

    response = await client.get(f"{TASKS}/task-123")

    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"


@pytest.mark.parametrize("count", [100, 101])
async def test_queue_bulk_aggregation_only_above_100_codes(
    client,
    monkeypatch,
    product_service,
    count,
):
    product_service.batch_repository.find_for_update.return_value = SimpleNamespace(
        is_closed=False
    )
    queue = Mock(return_value=SimpleNamespace(id="aggregation-task"))
    monkeypatch.setattr(aggregate_products, "delay", queue)
    codes = [f"CODE{number}" for number in range(count)]

    response = await client.post(
        f"{BATCHES}/7/aggregate-async", json={"unique_codes": codes}
    )

    if count == 100:
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"
        queue.assert_not_called()
    else:
        assert response.status_code == 202
        assert response.json() == {"task_id": "aggregation-task", "status": "PENDING"}
        queue.assert_called_once_with(7, codes)


async def test_queue_batch_report(
    client,
    monkeypatch,
    file_service,
):
    file_service.repository.find_for_update.return_value = SimpleNamespace(id=7)
    queue = Mock(return_value=SimpleNamespace(id="report-task"))
    monkeypatch.setattr(generate_batch_report, "delay", queue)

    response = await client.post(
        f"{BATCHES}/7/reports", json={"format": "pdf", "email": "reports@example.org"}
    )

    assert response.status_code == 202
    assert response.json() == {"task_id": "report-task", "status": "PENDING"}
    queue.assert_called_once_with(7, "pdf", "reports@example.org")


async def test_queue_csv_export_with_filters(
    client,
    monkeypatch,
    file_service,
):
    queue = Mock(return_value=SimpleNamespace(id="export-task"))
    monkeypatch.setattr(export_batches, "delay", queue)
    payload = {
        "format": "csv",
        "filters": {
            "is_closed": False,
            "date_from": "2024-01-01",
            "date_to": "2024-01-31",
        },
    }

    response = await client.post(f"{BATCHES}/export", json=payload)

    assert response.status_code == 202
    assert response.json() == {"task_id": "export-task", "status": "PENDING"}
    queue.assert_called_once_with(payload)


async def test_upload_and_queue_csv_import(
    client,
    monkeypatch,
    file_service,
):
    storage_upload = Mock()
    monkeypatch.setattr(MinioService, "__init__", lambda self: None)
    monkeypatch.setattr(MinioService, "upload", storage_upload)
    queue = Mock(return_value=SimpleNamespace(id="import-task"))
    monkeypatch.setattr(import_batches, "delay", queue)
    content = "НомерПартии;ДатаПартии\n22222;2024-01-30".encode()

    response = await client.post(
        f"{BATCHES}/import", files={"file": ("batches.csv", content, "text/csv")}
    )

    assert response.status_code == 202
    assert response.json() == {"task_id": "import-task", "status": "PENDING"}
    storage_upload.assert_called_once()
    bucket, name, uploaded = storage_upload.call_args.args
    assert bucket == settings.minio_bucket_imports
    assert Path(name).suffix == ".csv"
    assert uploaded == content
    queue.assert_called_once_with(name)


@pytest.mark.parametrize(
    ("filename", "content", "code"),
    [
        ("batches.txt", b"invalid type", "invalid_file_type"),
        ("batches.csv", b"", "empty_file"),
    ],
)
async def test_import_rejects_invalid_files(
    client,
    monkeypatch,
    file_service,
    filename,
    content,
    code,
):
    queue = Mock()
    monkeypatch.setattr(import_batches, "delay", queue)

    response = await client.post(
        f"{BATCHES}/import", files={"file": (filename, content)}
    )

    assert response.status_code == 422
    assert response.json()["code"] == code
    queue.assert_not_called()
