from datetime import UTC, date, datetime, time, timedelta
from statistics import fmean
from zoneinfo import ZoneInfo

from ...api.v1.schemas.batch import (
    BatchComparisonAverages,
    BatchComparisonItem,
    BatchComparisonResponse,
)
from ...core.cache import refresh_dashboard_cache
from ...core.exceptions import AppException
from ...data.models.batch import Batch
from ...data.repositories.batch_repository import BatchRepository


def batch_elapsed_hours(batch: Batch, now: datetime) -> float:
    elapsed_until = min(now, batch.shift_end)
    if batch.is_closed and batch.closed_at is not None:
        elapsed_until = min(elapsed_until, batch.closed_at)
    return max(0.0, (elapsed_until - batch.shift_start).total_seconds() / 3600)


async def compare_batches(
    repository: BatchRepository,
    batch_ids: list[int],
) -> BatchComparisonResponse:
    rows = {
        batch.id: (batch, total, aggregated)
        for batch, total, aggregated in await repository.find_statistics_by_ids(batch_ids)
    }
    now = datetime.now(UTC)
    items = []
    for batch_id in batch_ids:
        row = rows.get(batch_id)
        if row is None:
            raise AppException(
                f"Партия {batch_id} не найдена",
                status_code=404,
                code="batch_not_found",
            )
        batch, total, aggregated = row
        duration = batch_elapsed_hours(batch, now)
        items.append(
            BatchComparisonItem(
                batch_id=batch_id,
                total=total,
                aggregated=aggregated,
                aggregation_rate=round(aggregated * 100 / total, 2) if total else 0.0,
                duration_hours=round(duration, 2),
                units_per_hour=round(aggregated / duration, 2) if duration else 0.0,
            )
        )

    return BatchComparisonResponse(
        items=items,
        averages=BatchComparisonAverages(
            total=fmean(item.total for item in items),
            aggregated=fmean(item.aggregated for item in items),
            aggregation_rate=round(fmean(item.aggregation_rate for item in items), 2),
            duration_hours=round(fmean(item.duration_hours for item in items), 2),
            units_per_hour=round(fmean(item.units_per_hour for item in items), 2),
        ),
    )


async def get_dashboard(
    repository: BatchRepository,
    day: date | None = None,
    work_center_name: str | None = None,
) -> dict:
    if day is not None or work_center_name is not None:
        moscow = ZoneInfo("Europe/Moscow")
        day = day or datetime.now(moscow).date()
        midnight = datetime.combine(day, time.min, moscow)
        count = await repository.count_aggregated(
            midnight.astimezone(UTC),
            (midnight + timedelta(days=1)).astimezone(UTC),
            work_center_name,
        )
        return {"day": day.isoformat(), "work_center_name": work_center_name, "products_aggregated": count}

    return await refresh_dashboard_cache(lambda: load_dashboard(repository), prefer_cached=True)


async def load_dashboard(repository: BatchRepository) -> dict:
    now = datetime.now(UTC)
    midnight = now.astimezone(ZoneInfo("Europe/Moscow")).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    summary = {"total_batches": 0, "closed_batches": 0, "total_products": 0, "aggregated": 0}
    shifts: dict[str, dict[str, int]] = {}
    centers: dict[int, dict[str, int]] = {}
    center_details: dict[int, dict[str, int | str]] = {}

    for shift, center_id, identifier, name, batches, closed, products, aggregated in (
        await repository.dashboard_groups()
    ):
        summary["closed_batches"] += closed
        center_details[center_id] = {"id": center_id, "identifier": identifier, "name": name}
        for counts in (
            summary,
            shifts.setdefault(shift, {"total_batches": 0, "total_products": 0, "aggregated": 0}),
            centers.setdefault(center_id, {"total_batches": 0, "total_products": 0, "aggregated": 0}),
        ):
            counts["total_batches"] += batches
            counts["total_products"] += products
            counts["aggregated"] += aggregated

    def with_rate(counts: dict[str, int]) -> dict[str, int | float]:
        products = counts["total_products"]
        return {
            **counts,
            "aggregation_rate": round(counts["aggregated"] * 100 / products, 2) if products else 0.0,
        }

    top_centers = sorted(centers, key=lambda center_id: (-centers[center_id]["total_batches"], center_id))
    return {
        "summary": {
            **with_rate(summary),
            "active_batches": summary["total_batches"] - summary["closed_batches"],
        },
        "today": await repository.dashboard_today(
            midnight.astimezone(UTC), (midnight + timedelta(days=1)).astimezone(UTC)
        ),
        "by_shift": [
            {"shift": shift, **with_rate(counts)} for shift, counts in sorted(shifts.items())
        ],
        "top_work_centers": [
            {**center_details[center_id], **with_rate(centers[center_id])}
            for center_id in top_centers[:5]
        ],
        "cached_at": now.isoformat().replace("+00:00", "Z"),
    }
