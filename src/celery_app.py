import logging

from celery import Celery, Task
from celery.schedules import crontab
from redis.exceptions import RedisError

from .core.config import settings

logger = logging.getLogger(__name__)


def report_task_progress(
    task: Task,
    current: int,
    total: int,
) -> None:
    try:
        task.update_state(
            state="PROGRESS",
            meta={
                "current": current,
                "total": total,
                "progress": 100 * current // total if total else 0,
            },
        )
    except RedisError:
        logger.warning("Не удалось записать прогресс задачи %s", task.name, exc_info=True)


celery_app = Celery(
    "production_control",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    redis_socket_connect_timeout=2.0,
    redis_socket_timeout=2.0,
    timezone="Europe/Moscow",
    include=[
        "src.tasks.webhooks",
        "src.tasks.aggregation",
        "src.tasks.reports",
        "src.tasks.imports",
        "src.tasks.exports",
        "src.tasks.scheduled",
    ],
)
celery_app.conf.beat_schedule = {
    "auto-close-expired-batches": {
        "task": "auto_close_expired_batches",
        "schedule": crontab(hour=1, minute=0),
    },
    "cleanup-old-files": {
        "task": "cleanup_old_files",
        "schedule": crontab(hour=2, minute=0),
    },
    "update-cached-statistics": {
        "task": "update_cached_statistics",
        "schedule": 300.0,
    },
    "retry-failed-webhooks": {
        "task": "retry_failed_webhooks",
        "schedule": 900.0,
    }
}
