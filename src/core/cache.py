import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import settings

logger = logging.getLogger(__name__)


async def invalidate_batch_cache(batch_id: int) -> None:
    try:
        async with Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2) as redis:
            await redis.delete(f"batch_detail:{batch_id}", f"batch_statistics:{batch_id}", "dashboard_stats")
            async for key in redis.scan_iter(match="batches_list:*"):
                await redis.delete(key)
    except RedisError:
        logger.exception("Не удалось сбросить кэш после изменения партии %s", batch_id)
