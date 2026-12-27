from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.core.dependencies import get_batch_service, get_product_service
from src.data.repositories.product_repository import ProductRepository
from src.data.repositories.work_center_repository import WorkCenterRepository
from src.domain.services.batch_service import BatchService
from src.domain.services.product_service import ProductService
from src.domain.services.webhook_service import WebhookService
from src.tasks.webhooks import send_webhook_delivery

pytestmark = pytest.mark.asyncio

BATCHES = "/api/v1/batches"
PRODUCTS = "/api/v1/products"


@pytest.fixture
def batch_input():
    return {
        "СтатусЗакрытия": False,
        "ПредставлениеЗаданияНаСмену": "Изготовить 1000 болтов М10",
        "РабочийЦентр": "Цех №1",
        "ИдентификаторРЦ": "RC-001",
        "Смена": "Первая",
        "Бригада": "Бригада Иванова",
        "НомерПартии": 22222,
        "ДатаПартии": "2024-01-30",
        "Номенклатура": "Болт М10х50",
        "КодЕКН": "EKN-12345",
        "ДатаВремяНачалаСмены": "2024-01-30T08:00:00",
        "ДатаВремяОкончанияСмены": "2024-01-30T20:00:00",
    }


@pytest.fixture
def batch():
    return SimpleNamespace(
        id=1,
        is_closed=False,
        closed_at=None,
        task_description="Изготовить 1000 болтов М10",
        work_center_id=7,
        shift="Первая",
        team="Бригада Иванова",
        batch_number=22222,
        batch_date=date(2024, 1, 30),
        nomenclature="Болт М10х50",
        ekn_code="EKN-12345",
        shift_start=datetime(2024, 1, 30, 5, tzinfo=UTC),
        shift_end=datetime(2024, 1, 30, 17, tzinfo=UTC),
    )


@pytest.fixture
def work_center():
    return SimpleNamespace(id=7, identifier="RC-001", name="Цех №1")


@pytest.fixture
def product():
    return SimpleNamespace(
        id=10,
        batch_id=1,
        unique_code="CODE001",
        is_aggregated=False,
        aggregated_at=None,
    )


@pytest.fixture
def batch_service(
    app,
    monkeypatch,
    batch_repository,
    webhook_repository,
    redis_pipeline,
):
    work_centers = Mock(spec=WorkCenterRepository)
    service = BatchService(
        batch_repository, work_centers, WebhookService(webhook_repository)
    )
    monkeypatch.setitem(app.dependency_overrides, get_batch_service, lambda: service)
    return service


@pytest.fixture
def product_repository(
    app,
    monkeypatch,
    batch_repository,
    webhook_repository,
    redis_pipeline,
):
    repository = Mock(spec=ProductRepository)
    service = ProductService(
        batch_repository, repository, WebhookService(webhook_repository)
    )
    monkeypatch.setitem(app.dependency_overrides, get_product_service, lambda: service)
    return repository


async def test_create_batches_with_a_duplicate(
    client,
    monkeypatch,
    batch_input,
    batch,
    work_center,
    batch_service,
    webhook_repository,
):
    batch_service.batch_repository.create_if_missing.side_effect = [batch, None]
    batch_service.work_center_repository.get_or_create_work_center.return_value = (
        work_center
    )
    webhook_repository.create_deliveries.return_value = [11]
    publish = Mock()
    monkeypatch.setattr(send_webhook_delivery, "delay", publish)

    response = await client.post(BATCHES, json=[batch_input, batch_input])

    assert response.status_code == 201
    body = response.json()
    assert len(body["created"]) == 1
    created = body["created"][0]
    assert created["batch_number"] == 22222
    assert created["work_center"] == {"id": 7, "identifier": "RC-001", "name": "Цех №1"}
    assert created["shift_start"] == "2024-01-30T05:00:00Z"
    assert created["shift_end"] == "2024-01-30T17:00:00Z"
    assert body["skipped"] == [
        {"batch_number": 22222, "batch_date": "2024-01-30", "reason": "already_exists"}
    ]
    assert webhook_repository.create_deliveries.await_count == 1
    event, payload = webhook_repository.create_deliveries.await_args.args
    assert event == "batch_created"
    assert payload["data"] == created
    publish.assert_called_once_with(11)


async def test_create_batches_rejects_reversed_shift(
    client,
    batch_service,
    batch_input,
):
    batch_input["ДатаВремяОкончанияСмены"] = "2024-01-30T07:59:00"

    response = await client.post(BATCHES, json=[batch_input])

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    batch_service.batch_repository.create_if_missing.assert_not_awaited()


async def test_read_batch_includes_work_center_and_products(
    client,
    batch_service,
    batch,
    work_center,
    product,
):
    batch_service.batch_repository.find_details.return_value = (
        batch,
        work_center,
        [product],
    )

    response = await client.get(f"{BATCHES}/1")

    assert response.status_code == 200
    assert response.json() == {
        "id": 1,
        "is_closed": False,
        "closed_at": None,
        "batch_number": 22222,
        "batch_date": "2024-01-30",
        "nomenclature": "Болт М10х50",
        "work_center": {"id": 7, "identifier": "RC-001", "name": "Цех №1"},
        "products": [
            {
                "id": 10,
                "unique_code": "CODE001",
                "is_aggregated": False,
                "aggregated_at": None,
            }
        ],
    }


async def test_read_missing_batch(client, batch_service):
    batch_service.batch_repository.find_details.return_value = None

    response = await client.get(f"{BATCHES}/99")

    assert response.status_code == 404
    assert response.json() == {"detail": "Партия не найдена", "code": "batch_not_found"}


async def test_list_batches_filters_and_paginates(
    client,
    batch_service,
    batch,
    work_center,
):
    repository = batch_service.batch_repository
    repository.find_by_filters.return_value = ([(batch, work_center)], 4)

    response = await client.get(
        BATCHES,
        params={
            "is_closed": "false",
            "work_center_identifier": "RC-001",
            "offset": 2,
            "limit": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("total", "offset", "limit")} == {
        "total": 4,
        "offset": 2,
        "limit": 1,
    }
    assert [item["id"] for item in body["items"]] == [1]
    filters = repository.find_by_filters.await_args.kwargs
    assert filters["work_center_identifier"] == "RC-001"
    assert filters["is_closed"] is False
    assert (filters["offset"], filters["limit"]) == (2, 1)


@pytest.mark.parametrize(
    "params", [{"limit": 101}, {"date_from": "2024-02-01", "date_to": "2024-01-01"}]
)
async def test_list_batches_rejects_invalid_filters(
    client,
    batch_service,
    params,
):
    response = await client.get(BATCHES, params=params)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    batch_service.batch_repository.find_by_filters.assert_not_awaited()


async def test_close_and_reopen_batch(
    client,
    batch_service,
    batch,
    work_center,
    webhook_repository,
):
    batch_service.batch_repository.find_details.return_value = (batch, work_center, [])

    closed = await client.patch(f"{BATCHES}/1", json={"is_closed": True})
    reopened = await client.patch(f"{BATCHES}/1", json={"is_closed": False})

    assert closed.status_code == reopened.status_code == 200
    assert closed.json()["is_closed"] is True
    closed_at = closed.json()["closed_at"]
    assert datetime.fromisoformat(closed_at).tzinfo == UTC
    assert reopened.json()["is_closed"] is False
    assert reopened.json()["closed_at"] is None
    assert webhook_repository.create_deliveries.await_count == 1
    event, payload = webhook_repository.create_deliveries.await_args.args
    assert event == "batch_closed"
    assert payload["data"]["closed_at"] == closed_at


@pytest.mark.parametrize(
    "changes", [{"id": 2}, {"batch_number": 123}, {"batch_date": "2024-03-01"}]
)
async def test_patch_batch_rejects_immutable_fields(
    client,
    batch_service,
    changes,
):
    response = await client.patch(f"{BATCHES}/1", json=changes)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    batch_service.batch_repository.find_details.assert_not_awaited()


@pytest.mark.parametrize(
    ("is_closed", "closed_at"),
    [(False, "2024-01-30T09:00:00Z"), (True, None)],
)
async def test_patch_batch_rejects_client_supplied_closed_at(
    client,
    batch_service,
    batch,
    work_center,
    is_closed,
    closed_at,
):
    batch.is_closed = is_closed
    original = batch.shift_end if is_closed else None
    batch.closed_at = original
    batch_service.batch_repository.find_details.return_value = (batch, work_center, [])

    response = await client.patch(f"{BATCHES}/1", json={"closed_at": closed_at})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert batch.closed_at == original
    batch_service.batch_repository.find_details.assert_not_awaited()


async def test_batch_statistics_http_response(
    client,
    batch_service,
    batch,
):
    batch.is_closed = True
    batch.closed_at = batch.shift_end
    batch_service.batch_repository.find_statistics.return_value = (batch, 20, 12)

    response = await client.get(f"{BATCHES}/1/statistics")

    assert response.status_code == 200
    assert response.json() == {
        "production_stats": {
            "total": 20,
            "aggregated": 12,
            "remaining": 8,
            "aggregation_rate": 60,
        },
        "timeline": {
            "shift_duration_hours": 12,
            "elapsed_hours": 12,
            "units_per_hour": 1,
            "estimated_completion_at": None,
        },
        "team_performance": {
            "team": "Бригада Иванова",
            "average_units_per_hour": 1,
            "efficiency": 60,
        },
    }


async def test_create_products_reports_existing_codes(
    client,
    batch_repository,
    product_repository,
    batch,
):
    batch_repository.find_for_update.return_value = batch
    product_repository.create_missing.return_value = {"CODE002"}

    response = await client.post(
        PRODUCTS, json={"batch_id": 1, "unique_codes": ["CODE001", "CODE002"]}
    )

    assert response.status_code == 201
    assert response.json() == {
        "created": 1,
        "skipped": [{"code": "CODE001", "reason": "already_exists"}],
    }


async def test_create_products_rejects_closed_batch(
    client,
    batch_repository,
    product_repository,
    batch,
):
    batch.is_closed = True
    batch_repository.find_for_update.return_value = batch

    response = await client.post(
        PRODUCTS, json={"batch_id": 1, "unique_codes": ["CODE001"]}
    )

    assert response.status_code == 409
    assert response.json()["code"] == "batch_closed"
    product_repository.create_missing.assert_not_awaited()


async def test_aggregate_product_and_enqueue_webhook(
    client,
    monkeypatch,
    batch_repository,
    product_repository,
    webhook_repository,
    batch,
    product,
):
    batch_repository.find_for_update.return_value = batch
    product_repository.find_by_code.return_value = product
    webhook_repository.create_deliveries.return_value = [12]
    publish = Mock()
    monkeypatch.setattr(send_webhook_delivery, "delay", publish)

    response = await client.post(
        f"{BATCHES}/1/aggregate", json={"unique_code": "CODE001"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["unique_code"] == "CODE001"
    assert body["is_aggregated"] is True
    assert datetime.fromisoformat(body["aggregated_at"]).tzinfo == UTC
    event, payload = webhook_repository.create_deliveries.await_args.args
    assert event == "product_aggregated"
    assert payload["data"] == {"batch_id": 1, **body}
    publish.assert_called_once_with(12)


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("product_not_found", 404),
        ("wrong_batch", 409),
        ("already_aggregated", 409),
        ("batch_closed", 409),
    ],
)
async def test_aggregate_product_errors(
    client,
    batch_repository,
    product_repository,
    webhook_repository,
    batch,
    product,
    code,
    status,
):
    batch.is_closed = code == "batch_closed"
    batch_repository.find_for_update.return_value = batch
    product.batch_id = 2 if code == "wrong_batch" else 1
    product.is_aggregated = code == "already_aggregated"
    product.aggregated_at = datetime(2024, 1, 30, 6, tzinfo=UTC)
    product_repository.find_by_code.return_value = (
        None if code == "product_not_found" else product
    )

    response = await client.post(
        f"{BATCHES}/1/aggregate", json={"unique_code": "CODE001"}
    )

    assert response.status_code == status
    assert response.json()["code"] == code
    if code == "already_aggregated":
        assert response.json()["aggregated_at"] == "2024-01-30T06:00:00Z"
    webhook_repository.create_deliveries.assert_not_awaited()
