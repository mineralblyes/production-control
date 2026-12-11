from unittest.mock import AsyncMock, MagicMock, call

import pytest
from redis.exceptions import RedisError, WatchError

from src.api.v1.schemas.batch import BatchListParams
from src.core import cache


@pytest.fixture
def redis_pipeline(monkeypatch):
    redis = MagicMock()
    pipeline = MagicMock()
    redis.__aenter__.return_value = redis
    redis.pipeline.return_value = pipeline
    pipeline.__aenter__.return_value = pipeline
    pipeline.watch = AsyncMock()
    pipeline.get = AsyncMock()
    pipeline.execute = AsyncMock()
    monkeypatch.setattr(cache, "_redis", lambda: redis)
    return redis, pipeline


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, '{"limit":25}', "invalid json"])
async def test_cached_list_loads_only_when_needed(redis_pipeline, stored):
    _, pipeline = redis_pipeline
    pipeline.get.side_effect = ["2", stored]
    load = AsyncMock(return_value=BatchListParams(limit=25))
    cached = cache.cached(
        ttl=60, key_prefix="batches_list", response_model=BatchListParams
    )(load)

    assert (await cached(None, BatchListParams())).limit == 25

    pipeline.watch.assert_awaited_once_with("batches_list_generation")
    key = pipeline.get.await_args.args[0]
    assert key.startswith("batches_list:")
    if stored == '{"limit":25}':
        load.assert_not_awaited()
        pipeline.execute.assert_not_awaited()
    else:
        load.assert_awaited_once()
        pipeline.set.assert_called_once_with(
            key, BatchListParams(limit=25).model_dump_json(), ex=60
        )
        pipeline.execute.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RedisError, WatchError])
async def test_batch_read_returns_fresh_data_when_cache_write_fails(
    redis_pipeline, error
):
    _, pipeline = redis_pipeline
    pipeline.get.return_value = None
    pipeline.execute.side_effect = error("cache write failed")
    load = AsyncMock(return_value=BatchListParams(limit=25))
    cached = cache.cached(
        ttl=60, key_prefix="batch_detail", response_model=BatchListParams
    )(load)

    assert (await cached(None, 7)).limit == 25
    pipeline.get.assert_awaited_once_with("batch_detail:7")


@pytest.mark.asyncio
async def test_invalidation_clears_dashboard_list_and_affected_batch_keys(
    redis_pipeline,
):
    redis, pipeline = redis_pipeline
    redis.scan_iter.return_value.__aiter__.return_value = ["batches_list:old"]
    redis.delete = AsyncMock()

    await cache.invalidate_batch_cache(7)

    assert pipeline.delete.call_args_list == [
        call("dashboard_stats"),
        call("batch_detail:7", "batch_statistics:7"),
    ]
    pipeline.incr.assert_any_call("batches_list_generation")
    pipeline.execute.assert_awaited_once()
    redis.scan_iter.assert_called_once_with(match="batches_list:*")
    redis.delete.assert_awaited_once_with("batches_list:old")
