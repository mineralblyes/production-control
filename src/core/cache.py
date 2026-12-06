import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from hashlib import sha256

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import settings

logger = logging.getLogger(__name__)


def _redis() -> Redis:
    return Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2, decode_responses=True)


def cached[Result: BaseModel](*, ttl: int, key_prefix: str, response_model: type[Result]):
    def decorate[Service, Params: BaseModel](read: Callable[[Service, Params], Awaitable[Result]]):
        @wraps(read)
        async def read_cached(service: Service, filters: Params) -> Result:
            async with _redis() as redis:
                try:
                    generation = await redis.get(f"{key_prefix}_generation") or "0"
                    fingerprint = sha256(f"{generation}:{filters.model_dump_json()}".encode()).hexdigest()
                    key = f"{key_prefix}:{fingerprint}"
                    stored = await redis.get(key)
                except RedisError:
                    logger.warning("Не удалось прочитать кэш %s", key_prefix, exc_info=True)
                    return await read(service, filters)

                if stored is not None:
                    try:
                        return response_model.model_validate_json(stored)
                    except ValidationError:
                        logger.warning("Некорректная запись кэша %s", key_prefix)

                result = await read(service, filters)
                try:
                    await redis.set(key, result.model_dump_json(), ex=ttl)
                except RedisError:
                    logger.warning("Не удалось записать кэш %s", key_prefix, exc_info=True)
                return result

        return read_cached

    return decorate


async def _invalidate_batch_keys(*keys: str) -> None:
    try:
        async with _redis() as redis:
            # Запрос, начатый до обновления, может записать результат только в старую версию списка.
            await redis.incr("batches_list_generation")
            await redis.delete("dashboard_stats", *keys)
            async for key in redis.scan_iter(match="batches_list:*"):
                await redis.delete(key)
    except RedisError:
        logger.exception("Не удалось сбросить кэш партий")


async def invalidate_batch_list_cache() -> None:
    await _invalidate_batch_keys()


async def invalidate_batch_cache(batch_id: int) -> None:
    await _invalidate_batch_keys(f"batch_detail:{batch_id}", f"batch_statistics:{batch_id}")
