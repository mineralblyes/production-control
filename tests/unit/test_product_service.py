from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest
from kombu.exceptions import OperationalError

from src.api.v1.schemas.product import ProductCreate
from src.core.exceptions import AppException
from src.data.models.batch import Batch
from src.data.models.product import Product
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.product_repository import ProductRepository
from src.domain.services import product_service
from src.domain.services.webhook_service import WebhookService
from src.tasks.aggregation import aggregate_products

pytestmark = pytest.mark.asyncio
AGGREGATED_AT = datetime(2024, 1, 30, 10, tzinfo=UTC)


@pytest.fixture
def service(monkeypatch):
    batches = MagicMock(spec=BatchRepository)
    batches.session = MagicMock()
    batches.find_for_update.return_value = Batch(id=7, is_closed=False)
    products = MagicMock(spec=ProductRepository)
    webhooks = MagicMock(spec=WebhookService)
    webhooks.record_event.return_value = [101]
    monkeypatch.setattr(product_service, "invalidate_batch_cache", AsyncMock())
    monkeypatch.setattr(
        product_service,
        "datetime",
        Mock(wraps=datetime, now=Mock(return_value=AGGREGATED_AT)),
    )
    return product_service.ProductService(batches, products, webhooks)


def product(
    code,
    *,
    batch_id=7,
    aggregated_at=None,
):
    return Product(
        id=10,
        unique_code=code,
        batch_id=batch_id,
        is_aggregated=aggregated_at is not None,
        aggregated_at=aggregated_at,
    )


@pytest.mark.parametrize("inserted", [{"NEW"}, set()], ids=["partial", "all-skipped"])
async def test_create_products_reports_existing_and_repeated_codes(service, inserted):
    service.product_repository.create_missing.return_value = inserted.copy()

    result = await service.create_products(
        ProductCreate(batch_id=7, unique_codes=["EXISTING", "NEW", "NEW"])
    )

    assert result.created == len(inserted)
    expected_codes = ["EXISTING", "NEW"] if inserted else ["EXISTING", "NEW", "NEW"]
    assert [item.model_dump() for item in result.skipped] == [
        {"code": code, "reason": "already_exists"} for code in expected_codes
    ]
    service.product_repository.create_missing.assert_awaited_once_with(
        7, ["EXISTING", "NEW", "NEW"]
    )
    invalidate_batch_cache = cast(AsyncMock, product_service.invalidate_batch_cache)
    if inserted:
        invalidate_batch_cache.assert_awaited_once_with(7)
    else:
        invalidate_batch_cache.assert_not_awaited()


@pytest.mark.parametrize(
    "method",
    ["create_products", "aggregate_product", "aggregate_many", "submit_aggregation"],
)
@pytest.mark.parametrize(
    ("batch", "status", "code"),
    [
        (None, 404, "batch_not_found"),
        (Batch(id=7, is_closed=True), 409, "batch_closed"),
    ],
    ids=["missing-batch", "closed-batch"],
)
async def test_product_operations_require_an_open_batch(
    service,
    monkeypatch,
    method,
    batch,
    status,
    code,
):
    service.batch_repository.find_for_update.return_value = batch
    enqueue = Mock()
    monkeypatch.setattr(aggregate_products, "delay", enqueue)
    arguments = {
        "create_products": (ProductCreate(batch_id=7, unique_codes=["NEW"]),),
        "aggregate_product": (7, "NEW"),
        "aggregate_many": (7, ["NEW"], Mock()),
        "submit_aggregation": (7, ["NEW"]),
    }

    with pytest.raises(AppException) as error:
        await getattr(service, method)(*arguments[method])

    assert (error.value.status_code, error.value.code) == (status, code)
    assert service.product_repository.mock_calls == []
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, product_service.invalidate_batch_cache).assert_not_awaited()
    enqueue.assert_not_called()


async def test_aggregate_product_sets_timestamp_and_records_event(service):
    item = product("NEW")
    service.product_repository.find_by_code.return_value = item
    result, delivery_ids = await service.aggregate_product(7, "NEW")

    assert result.id == 10
    assert result.unique_code == "NEW"
    assert result.is_aggregated is item.is_aggregated is True
    assert result.aggregated_at == item.aggregated_at == AGGREGATED_AT
    assert delivery_ids == [101]
    service.webhook_service.record_event.assert_awaited_once_with(
        "product_aggregated",
        {
            "id": 10,
            "unique_code": "NEW",
            "is_aggregated": True,
            "aggregated_at": "2024-01-30T10:00:00Z",
            "batch_id": 7,
        },
        occurred_at=result.aggregated_at,
    )
    cast(AsyncMock, product_service.invalidate_batch_cache).assert_awaited_once_with(
        7, include_list=False
    )


@pytest.mark.parametrize(
    ("item", "status", "code", "extra"),
    [
        (None, 404, "product_not_found", {}),
        (product("CODE", batch_id=8), 409, "wrong_batch", {}),
        (
            product("CODE", aggregated_at=AGGREGATED_AT),
            409,
            "already_aggregated",
            {"aggregated_at": "2024-01-30T10:00:00Z"},
        ),
    ],
    ids=["missing-product", "wrong-batch", "already-aggregated"],
)
async def test_rejected_aggregation_does_not_record_event(
    service,
    item,
    status,
    code,
    extra,
):
    service.product_repository.find_by_code.return_value = item

    with pytest.raises(AppException) as error:
        await service.aggregate_product(7, "CODE")

    assert (error.value.status_code, error.value.code, error.value.extra) == (
        status,
        code,
        extra,
    )
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, product_service.invalidate_batch_cache).assert_not_awaited()


async def test_aggregate_many_processes_chunks_and_reports_rejected_codes(service):
    accepted = [f"CODE-{number:03d}" for number in range(97)]
    codes = [*accepted, "MISSING", "OTHER", "DONE", accepted[0], "LAST"]
    repository = service.product_repository
    repository.find_by_codes.side_effect = [
        [
            *(product(code) for code in accepted),
            product("OTHER", batch_id=8),
            product("DONE", aggregated_at=AGGREGATED_AT),
        ],
        [product(accepted[0], aggregated_at=AGGREGATED_AT), product("LAST")],
    ]
    repository.aggregate_codes.side_effect = [
        [product(code, aggregated_at=AGGREGATED_AT) for code in accepted],
        [product("LAST", aggregated_at=AGGREGATED_AT)],
    ]
    service.webhook_service.record_event.side_effect = [
        [number] for number in range(1, 99)
    ]
    report_progress = Mock()

    result, delivery_ids = await service.aggregate_many(7, codes, report_progress)

    assert result.model_dump() == {
        "success": True,
        "total": 102,
        "aggregated": 98,
        "failed": 4,
        "errors": [
            {"code": "MISSING", "reason": "product_not_found"},
            {"code": "OTHER", "reason": "wrong_batch"},
            {"code": "DONE", "reason": "already_aggregated"},
            {"code": "CODE-000", "reason": "already_aggregated"},
        ],
    }
    assert [
        request.args[:2] for request in repository.aggregate_codes.await_args_list
    ] == [
        (7, accepted),
        (7, ["LAST"]),
    ]
    assert [
        event.args[0] for event in service.webhook_service.record_event.await_args_list
    ] == ["product_aggregated"] * 98
    assert [
        event.args[1]["unique_code"]
        for event in service.webhook_service.record_event.await_args_list
    ] == [*accepted, "LAST"]
    assert delivery_ids == list(range(1, 99))
    assert report_progress.call_args_list == [
        call(0, 102),
        call(100, 102),
        call(102, 102),
    ]
    cast(AsyncMock, product_service.invalidate_batch_cache).assert_awaited_once_with(
        7, include_list=False
    )


async def test_aggregate_many_skips_write_when_no_codes_are_eligible(service):
    service.product_repository.find_by_codes.return_value = []

    result, delivery_ids = await service.aggregate_many(7, ["MISSING"], Mock())

    assert (result.aggregated, result.failed, delivery_ids) == (0, 1, [])
    assert result.errors[0].reason == "product_not_found"
    service.product_repository.aggregate_codes.assert_not_awaited()
    service.webhook_service.record_event.assert_not_awaited()
    cast(AsyncMock, product_service.invalidate_batch_cache).assert_not_awaited()


async def test_submit_aggregation_returns_pending_task_id(service, monkeypatch):
    enqueue = Mock(return_value=SimpleNamespace(id="aggregation-123"))
    monkeypatch.setattr(aggregate_products, "delay", enqueue)
    codes = [f"CODE-{number}" for number in range(101)]

    result = await service.submit_aggregation(7, codes)

    assert result.model_dump() == {"task_id": "aggregation-123", "status": "PENDING"}
    enqueue.assert_called_once_with(7, codes)


async def test_submit_aggregation_reports_broker_unavailable(service, monkeypatch):
    monkeypatch.setattr(
        aggregate_products,
        "delay",
        Mock(side_effect=OperationalError("broker unavailable")),
    )

    with pytest.raises(AppException) as error:
        await service.submit_aggregation(7, ["NEW"])

    assert (error.value.status_code, error.value.code) == (
        503,
        "task_queue_unavailable",
    )
