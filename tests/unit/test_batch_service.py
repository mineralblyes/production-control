from datetime import UTC, date, datetime
from typing import cast
from unittest.mock import ANY, AsyncMock, MagicMock, Mock, call

import pytest
from sqlalchemy.exc import DataError

from src.api.v1.schemas.batch import BatchCreate, BatchListParams, BatchUpdate
from src.core import cache
from src.core.exceptions import AppException
from src.data.models.batch import Batch
from src.data.models.product import Product
from src.data.models.work_center import WorkCenter
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.work_center_repository import WorkCenterRepository
from src.domain.services import batch_service
from src.domain.services.webhook_service import WebhookService

pytestmark = pytest.mark.asyncio
NOW = datetime(2024, 1, 30, 9, tzinfo=UTC)


@pytest.fixture
def batch_input():
    return {
        "ПредставлениеЗаданияНаСмену": "Изготовить 100 болтов",
        "РабочийЦентр": "Цех №1",
        "ИдентификаторРЦ": "RC-001",
        "Смена": "1 смена",
        "Бригада": "Бригада Иванова",
        "НомерПартии": 22222,
        "ДатаПартии": "2024-01-30",
        "Номенклатура": "Болт М10х50",
        "КодЕКН": "EKN-12345",
        "ДатаВремяНачалаСмены": "2024-01-30T08:00:00Z",
        "ДатаВремяОкончанияСмены": "2024-01-30T12:00:00Z",
    }


@pytest.fixture
def batch():
    return Batch(
        id=7,
        is_closed=False,
        closed_at=None,
        task_description="Изготовить 100 болтов",
        work_center_id=5,
        shift="1 смена",
        team="Бригада Иванова",
        batch_number=22222,
        batch_date=date(2024, 1, 30),
        nomenclature="Болт М10х50",
        ekn_code="EKN-12345",
        shift_start=datetime(2024, 1, 30, 8, tzinfo=UTC),
        shift_end=datetime(2024, 1, 30, 12, tzinfo=UTC),
    )


@pytest.fixture
def center():
    return WorkCenter(id=5, identifier="RC-001", name="Цех №1")


@pytest.fixture
def service(
    monkeypatch,
    batch,
    center,
):
    batches = MagicMock(spec=BatchRepository)
    batches.session = MagicMock()
    batches.find_details.return_value = (batch, center, [])
    centers = MagicMock(spec=WorkCenterRepository)
    centers.get_or_create_work_center.return_value = center
    webhooks = MagicMock(spec=WebhookService)
    webhooks.record_event.return_value = [101]

    redis_context = MagicMock()
    redis = Mock()
    redis_context.__aenter__.return_value = redis
    redis.pipeline.return_value = MagicMock()
    pipeline = Mock(
        watch=AsyncMock(), get=AsyncMock(return_value=None), execute=AsyncMock()
    )
    redis.pipeline.return_value.__aenter__.return_value = pipeline
    monkeypatch.setattr(cache, "_redis", Mock(return_value=redis_context))

    for operation in (
        "invalidate_batch_list_cache",
        "invalidate_batch_cache",
        "invalidate_batches_cache",
        "enqueue_webhook_deliveries",
    ):
        monkeypatch.setattr(batch_service, operation, AsyncMock())
    monkeypatch.setattr(
        batch_service, "datetime", Mock(wraps=datetime, now=Mock(return_value=NOW))
    )
    return batch_service.BatchService(batches, centers, webhooks)


async def test_create_batch_creates_one_and_reports_duplicate(
    service,
    batch_input,
    batch,
):
    batch_repository = service.batch_repository
    batch_repository.create_if_missing.side_effect = [batch, None]
    savepoint = (
        batch_repository.session.begin_nested.return_value.__aenter__.return_value
    )
    savepoint.rollback = AsyncMock()
    data = BatchCreate.model_validate(batch_input)

    result = await service.create_batch([data, data])

    (created,) = result["created"]
    assert created.id == 7
    assert created.is_closed is False
    assert created.products == []
    assert created.work_center.model_dump() == {
        "id": 5,
        "identifier": "RC-001",
        "name": "Цех №1",
    }
    assert [item.model_dump(mode="json") for item in result["skipped"]] == [
        {"batch_number": 22222, "batch_date": "2024-01-30", "reason": "already_exists"}
    ]
    assert batch_repository.create_if_missing.await_args.kwargs["work_center_id"] == 5
    service.work_center_repository.get_or_create_work_center.assert_awaited_with(
        identifier="RC-001", name="Цех №1"
    )
    savepoint.rollback.assert_awaited_once()
    service.webhook_service.record_event.assert_awaited_once_with(
        "batch_created", created.model_dump(mode="json"), occurred_at=NOW
    )
    cast(AsyncMock, batch_service.enqueue_webhook_deliveries).assert_awaited_once_with(
        [101]
    )
    cast(AsyncMock, batch_service.invalidate_batch_list_cache).assert_awaited_once()


async def test_create_batch_only_duplicates_leave_cache_and_events_untouched(
    service, batch_input
):
    repository = service.batch_repository
    repository.create_if_missing.return_value = None
    repository.session.begin_nested.return_value.__aenter__.return_value.rollback = (
        AsyncMock()
    )

    result = await service.create_batch([BatchCreate.model_validate(batch_input)])

    assert result["created"] == []
    assert len(result["skipped"]) == 1
    assert result["skipped"][0].reason == "already_exists"
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, batch_service.invalidate_batch_list_cache).assert_not_awaited()


async def test_import_batches_reports_mixed_rows_and_completion(
    service,
    batch_input,
    batch,
):
    repository = service.batch_repository
    repository.session.begin_nested.return_value.__aenter__.return_value.rollback = (
        AsyncMock()
    )
    repository.create_if_missing.side_effect = [
        batch,
        None,
        DataError("INSERT", {}, ValueError("range")),
    ]
    service.webhook_service.record_event.side_effect = [[101], [102]]
    progress = Mock()

    result, delivery_ids = await service.import_batches(
        [(2, batch_input), (3, batch_input), (4, {}), (5, batch_input)],
        "import-1",
        progress,
    )

    assert (result["total"], result["created"], result["skipped"]) == (4, 1, 1)
    duplicate, invalid_form, invalid_data = result["errors"]
    assert duplicate == {"row": 3, "error": "duplicate_batch"}
    assert invalid_form["row"] == 4
    assert invalid_form["error"].startswith("ПредставлениеЗаданияНаСмену:")
    assert invalid_data == {"row": 5, "error": "invalid_data"}
    assert delivery_ids == [101, 102]
    progress.assert_called_once_with(4, 4)
    assert service.webhook_service.record_event.await_args_list == [
        call("batch_created", ANY, occurred_at=NOW),
        call("import_completed", {"task_id": "import-1", **result}, occurred_at=NOW),
    ]
    cast(AsyncMock, batch_service.invalidate_batch_list_cache).assert_awaited_once()


async def test_get_batches_returns_filtered_page_and_center(
    service,
    batch,
    center,
):
    service.batch_repository.find_by_filters.return_value = ([(batch, center)], 5)
    filters = BatchListParams(
        is_closed=False,
        batch_number=22222,
        batch_date=date(2024, 1, 30),
        date_from=date(2024, 1, 29),
        date_to=date(2024, 1, 31),
        work_center_identifier="RC-001",
        shift="1 смена",
        offset=2,
        limit=1,
    )

    result = await service.get_batches(filters)

    assert (result.total, result.offset, result.limit) == (5, 2, 1)
    (item,) = result.items
    assert (item.id, item.work_center.identifier) == (7, "RC-001")
    service.batch_repository.find_by_filters.assert_awaited_once_with(
        is_closed=False,
        batch_number=22222,
        batch_date=date(2024, 1, 30),
        batch_date_from=date(2024, 1, 29),
        batch_date_to=date(2024, 1, 31),
        work_center_identifier="RC-001",
        shift="1 смена",
        offset=2,
        limit=1,
    )


async def test_get_batch_includes_products(
    service,
    batch,
    center,
):
    product = Product(id=8, unique_code="ABC", is_aggregated=False)
    service.batch_repository.find_details.return_value = (batch, center, [product])

    result = await service.get_batch(7)

    assert result.id == 7
    assert result.work_center.identifier == "RC-001"
    assert [item.model_dump() for item in result.products] == [
        {"id": 8, "unique_code": "ABC", "is_aggregated": False, "aggregated_at": None}
    ]


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("get_batch", (7,)),
        ("get_batch_statistics", (7,)),
        ("update_batch", (7, BatchUpdate())),
    ],
)
async def test_unknown_batch_is_reported_as_not_found(
    service,
    method,
    args,
):
    service.batch_repository.find_details.return_value = None
    service.batch_repository.find_statistics.return_value = None

    with pytest.raises(AppException) as error:
        await getattr(service, method)(*args)

    assert (error.value.status_code, error.value.code) == (404, "batch_not_found")
    service.webhook_service.record_event.assert_not_awaited()


async def test_update_batch_records_closing_statistics_and_changed_fields(
    service,
    batch,
    center,
):
    service.batch_repository.find_details.return_value = (
        batch,
        center,
        [
            Product(id=8, unique_code="DONE", is_aggregated=True, aggregated_at=NOW),
            Product(id=9, unique_code="WAITING", is_aggregated=False),
        ],
    )
    service.webhook_service.record_event.side_effect = [[101], [102]]

    result = await service.update_batch(
        7, BatchUpdate(is_closed=True, nomenclature="Болт М8")
    )

    assert result.is_closed is True
    assert result.closed_at == batch.closed_at == NOW
    assert result.nomenclature == batch.nomenclature == "Болт М8"
    assert service.webhook_service.record_event.await_args_list == [
        call(
            "batch_closed",
            {
                "id": 7,
                "batch_number": 22222,
                "closed_at": "2024-01-30T09:00:00Z",
                "statistics": {
                    "total_products": 2,
                    "aggregated": 1,
                    "aggregation_rate": 50.0,
                },
            },
            occurred_at=NOW,
        ),
        call(
            "batch_updated",
            {"id": 7, "changed_fields": ["nomenclature"]},
            occurred_at=NOW,
        ),
    ]
    cast(AsyncMock, batch_service.invalidate_batch_cache).assert_awaited_once_with(7)
    cast(AsyncMock, batch_service.enqueue_webhook_deliveries).assert_awaited_once_with(
        [101, 102]
    )


async def test_reopen_batch_clears_closed_at(service, batch):
    batch.is_closed = True
    batch.closed_at = NOW

    result = await service.update_batch(7, BatchUpdate(is_closed=False))

    assert result.is_closed is False
    assert result.closed_at is batch.closed_at is None
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, batch_service.invalidate_batch_cache).assert_awaited_once_with(7)


async def test_repeated_close_preserves_original_closed_at(service, batch):
    original_closed_at = NOW.replace(hour=8)
    batch.is_closed = True
    batch.closed_at = original_closed_at

    result = await service.update_batch(7, BatchUpdate(is_closed=True))

    assert result.closed_at == batch.closed_at == original_closed_at
    service.webhook_service.record_event.assert_not_awaited()


async def test_update_batch_reassigns_work_center_by_identifier(service, batch):
    service.work_center_repository.find_work_center_by_identifier.return_value = (
        WorkCenter(id=6, identifier="RC-002", name="Цех №2")
    )

    result = await service.update_batch(7, BatchUpdate(work_center_identifier="RC-002"))

    assert (batch.work_center_id, result.work_center.identifier) == (6, "RC-002")
    service.work_center_repository.find_work_center_by_identifier.assert_awaited_once_with(
        "RC-002"
    )
    service.webhook_service.record_event.assert_awaited_once_with(
        "batch_updated",
        {"id": 7, "changed_fields": ["work_center_id"]},
        occurred_at=NOW,
    )


async def test_update_batch_with_same_value_does_not_record_change(service):
    result = await service.update_batch(7, BatchUpdate(nomenclature="Болт М10х50"))

    assert result.nomenclature == "Болт М10х50"
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, batch_service.invalidate_batch_cache).assert_not_awaited()


@pytest.mark.parametrize(
    ("update", "status", "code"),
    [
        (BatchUpdate(work_center_identifier="UNKNOWN"), 404, "work_center_not_found"),
        (BatchUpdate(shift_end=NOW.replace(hour=8)), 422, "validation_error"),
    ],
)
async def test_invalid_batch_update_has_no_side_effects(
    service,
    batch,
    update,
    status,
    code,
):
    service.work_center_repository.find_work_center_by_identifier.return_value = None

    with pytest.raises(AppException) as error:
        await service.update_batch(7, update)

    assert (error.value.status_code, error.value.code) == (status, code)
    assert batch.work_center_id == 5
    assert batch.shift_end == NOW.replace(hour=12)
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, batch_service.invalidate_batch_cache).assert_not_awaited()
    cast(AsyncMock, batch_service.enqueue_webhook_deliveries).assert_not_awaited()


@pytest.mark.parametrize(
    ("total", "aggregated", "remaining", "rate", "speed", "efficiency", "completion"),
    [(10, 2, 8, 20.0, 2.0, 80.0, NOW.replace(hour=13)), (0, 0, 0, 0.0, 0.0, 0.0, None)],
    ids=["in-progress", "empty"],
)
async def test_batch_statistics(
    service,
    batch,
    total,
    aggregated,
    remaining,
    rate,
    speed,
    efficiency,
    completion,
):
    service.batch_repository.find_statistics.return_value = (batch, total, aggregated)

    result = await service.get_batch_statistics(7)

    assert result.production_stats.model_dump() == {
        "total": total,
        "aggregated": aggregated,
        "remaining": remaining,
        "aggregation_rate": rate,
    }
    assert result.timeline.model_dump() == {
        "shift_duration_hours": 4.0,
        "elapsed_hours": 1.0,
        "units_per_hour": speed,
        "estimated_completion_at": completion,
    }
    assert result.team_performance.model_dump() == {
        "team": "Бригада Иванова",
        "average_units_per_hour": speed,
        "efficiency": efficiency,
    }


async def test_close_expired_batches_records_zero_statistics_for_empty_batch(
    service, batch
):
    repository = service.batch_repository
    repository.close_expired.return_value = [batch]
    repository.count_products.return_value = {}
    progress = Mock()

    result = await service.close_expired_batches(progress)

    assert result == (1, [101])
    assert progress.call_args_list == [call(0, 1), call(1, 1)]
    service.webhook_service.record_event.assert_awaited_once_with(
        "batch_closed",
        {
            "id": 7,
            "batch_number": 22222,
            "closed_at": "2024-01-30T09:00:00Z",
            "statistics": {
                "total_products": 0,
                "aggregated": 0,
                "aggregation_rate": 0.0,
            },
        },
        occurred_at=NOW,
    )
    invalidate_batches_cache = cast(AsyncMock, batch_service.invalidate_batches_cache)
    invalidate_batches_cache.assert_awaited_once_with([7])
