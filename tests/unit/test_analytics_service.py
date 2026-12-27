from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from src.core import cache
from src.core.exceptions import AppException
from src.data.repositories.batch_repository import BatchRepository
from src.domain.services import analytics_service


@pytest.mark.asyncio
async def test_compare_batches_preserves_request_order_and_calculates_averages():
    start = datetime(2024, 1, 1, 8, tzinfo=UTC)
    end = datetime(2024, 1, 1, 16, tzinfo=UTC)
    closed = SimpleNamespace(
        id=1,
        shift_start=start,
        shift_end=end,
        is_closed=True,
        closed_at=datetime(2024, 1, 1, 10, tzinfo=UTC),
    )
    open_batch = SimpleNamespace(
        id=2, shift_start=start, shift_end=end, is_closed=False
    )
    repository = Mock(spec=BatchRepository)
    repository.find_statistics_by_ids.return_value = [
        (closed, 10, 6),
        (open_batch, 0, 0),
    ]

    comparison = await analytics_service.compare_batches(repository, [2, 1])

    assert [item.model_dump() for item in comparison.items] == [
        {
            "batch_id": 2,
            "total": 0,
            "aggregated": 0,
            "aggregation_rate": 0.0,
            "duration_hours": 8.0,
            "units_per_hour": 0.0,
        },
        {
            "batch_id": 1,
            "total": 10,
            "aggregated": 6,
            "aggregation_rate": 60.0,
            "duration_hours": 2.0,
            "units_per_hour": 3.0,
        },
    ]
    assert comparison.averages.model_dump() == {
        "total": 5.0,
        "aggregated": 3.0,
        "aggregation_rate": 30.0,
        "duration_hours": 5.0,
        "units_per_hour": 1.5,
    }


@pytest.mark.asyncio
async def test_compare_batches_rejects_a_missing_batch():
    repository = Mock(spec=BatchRepository)
    repository.find_statistics_by_ids.return_value = []

    with pytest.raises(AppException) as error:
        await analytics_service.compare_batches(repository, [12, 13])

    assert (error.value.status_code, error.value.code) == (404, "batch_not_found")


@pytest.mark.asyncio
async def test_load_dashboard_sums_groups_and_uses_moscow_calendar_day(monkeypatch):
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2024, 1, 1, 22, tzinfo=UTC)
    monkeypatch.setattr(analytics_service, "datetime", clock)
    repository = Mock(spec=BatchRepository)
    repository.dashboard_groups.return_value = [
        ("1", 2, "WC2", "Packaging", 3, 1, 30, 9),
        ("2", 2, "WC2", "Packaging", 2, 1, 10, 9),
        ("1", 1, "WC1", "Assembly", 1, 0, 0, 0),
    ]
    repository.dashboard_today.return_value = {
        "batches_created": 2,
        "batches_closed": 1,
        "products_added": 10,
        "products_aggregated": 9,
    }

    dashboard = await analytics_service.load_dashboard(repository)

    assert dashboard["summary"] == {
        "total_batches": 6,
        "closed_batches": 2,
        "active_batches": 4,
        "total_products": 40,
        "aggregated": 18,
        "aggregation_rate": 45.0,
    }
    assert dashboard["by_shift"] == [
        {
            "shift": "1",
            "total_batches": 4,
            "total_products": 30,
            "aggregated": 9,
            "aggregation_rate": 30.0,
        },
        {
            "shift": "2",
            "total_batches": 2,
            "total_products": 10,
            "aggregated": 9,
            "aggregation_rate": 90.0,
        },
    ]
    assert [
        (center["id"], center["total_batches"], center["aggregation_rate"])
        for center in dashboard["top_work_centers"]
    ] == [(2, 5, 45.0), (1, 1, 0.0)]
    assert dashboard["today"]["batches_created"] == 2
    assert dashboard["cached_at"] == "2024-01-01T22:00:00Z"
    repository.dashboard_today.assert_awaited_once_with(
        datetime(2024, 1, 1, 21, tzinfo=UTC), datetime(2024, 1, 2, 21, tzinfo=UTC)
    )


@pytest.mark.asyncio
async def test_get_dashboard_returns_cached_statistics_without_reading_database(
    monkeypatch,
):
    redis = MagicMock()
    redis.__aenter__.return_value = redis
    pipeline = MagicMock()
    redis.pipeline.return_value = pipeline
    pipeline.__aenter__.return_value = pipeline
    pipeline.watch = AsyncMock()
    pipeline.get = AsyncMock(return_value='{"summary":{"total_batches":6}}')
    monkeypatch.setattr(cache, "_redis", lambda: redis)
    repository = Mock(spec=BatchRepository)

    dashboard = await analytics_service.get_dashboard(repository)

    assert dashboard == {"summary": {"total_batches": 6}}
    pipeline.get.assert_awaited_once_with("dashboard_stats")
    repository.dashboard_groups.assert_not_awaited()
