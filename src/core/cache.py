import json
import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from hashlib import sha256

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError, WatchError

from .config import settings

logger = logging.getLogger(__name__)


def _redis() -> Redis:
    return Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2, decode_responses=True)


def cached[Result: BaseModel](*, ttl: int, key_prefix: str, response_model: type[Result]):
    def decorate[Service, Params: (BaseModel, int)](read: Callable[[Service, Params], Awaitable[Result]]):
        @wraps(read)
        async def read_cached(service: Service, params: Params) -> Result:
            generation_key = f"{key_prefix}_generation"
            async with _redis() as redis, redis.pipeline() as cache:
                try:
                    await cache.watch(generation_key)
                    if isinstance(params, int):
                        key = f"{key_prefix}:{params}"
                    else:
                        generation = await cache.get(generation_key) or "0"
                        fingerprint = sha256(f"{generation}:{params.model_dump_json()}".encode()).hexdigest()
                        key = f"{key_prefix}:{fingerprint}"
                    stored = await cache.get(key)
                except RedisError:
                    logger.warning("Не удалось прочитать кэш %s", key_prefix, exc_info=True)
                    return await read(service, params)

                if stored is not None:
                    try:
                        return response_model.model_validate_json(stored)
                    except ValidationError:
                        logger.warning("Некорректная запись кэша %s", key_prefix)

                result = await read(service, params)
                try:
                    cache.multi()
                    cache.set(key, result.model_dump_json(), ex=ttl)
                    await cache.execute()
                except WatchError:
                    # Пока шло чтение БД, другая операция сбросила кэш.
                    pass
                except RedisError:
                    logger.warning("Не удалось записать кэш %s", key_prefix, exc_info=True)
                return result

        return read_cached

    return decorate


async def invalidate_batch_cache(batch_id: int | None = None, *, include_list: bool = True) -> None:
    await invalidate_batches_cache(
        [] if batch_id is None else [batch_id], include_list=include_list
    )


async def invalidate_batches_cache(batch_ids: list[int], *, include_list: bool = True) -> None:
    try:
        async with _redis() as redis:
            async with redis.pipeline() as cache:
                if include_list:
                    cache.incr("batches_list_generation")
                cache.incr("dashboard_stats_generation")
                cache.delete("dashboard_stats")
                if batch_ids:
                    cache.incr("batch_detail_generation")
                    cache.incr("batch_statistics_generation")
                    for batch_id in batch_ids:
                        cache.delete(f"batch_detail:{batch_id}", f"batch_statistics:{batch_id}")
                await cache.execute()
            if include_list:
                async for key in redis.scan_iter(match="batches_list:*"):
                    await redis.delete(key)
    except RedisError:
        logger.exception("Не удалось сбросить кэш партий")


async def invalidate_batch_list_cache() -> None:
    await invalidate_batch_cache()


async def refresh_dashboard_cache(
    load: Callable[[], Awaitable[dict]], *, prefer_cached: bool = False
) -> dict:
    statistics = None
    try:
        async with _redis() as redis, redis.pipeline() as cache:
            await cache.watch("dashboard_stats_generation", "dashboard_stats")
            if prefer_cached:
                stored = await cache.get("dashboard_stats")
                if stored is not None:
                    try:
                        cached_statistics = json.loads(stored)
                    except json.JSONDecodeError:
                        cached_statistics = None
                    if isinstance(cached_statistics, dict):
                        return cached_statistics
                    logger.warning("Некорректная запись кэша dashboard_stats")

            statistics = await load()
            cache.multi()
            cache.set("dashboard_stats", json.dumps(statistics, ensure_ascii=False), ex=300)
            await cache.execute()
    except RedisError:
        if not prefer_cached:
            raise
        logger.warning("Кэш dashboard_stats недоступен", exc_info=True)
    return statistics if statistics is not None else await load()
