from celery import Celery

from .core.config import settings

celery_app = Celery(
    "production_control",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    redis_socket_connect_timeout=2.0,
    redis_socket_timeout=2.0,
    include=["src.tasks.webhooks"],
)
celery_app.conf.beat_schedule = {
    "retry-failed-webhooks": {
        "task": "retry_failed_webhooks",
        "schedule": 900.0,
    }
}
