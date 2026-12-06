from celery.backends.base import DisabledBackend
from redis.exceptions import ConnectionError as RedisConnectionError, TimeoutError as RedisTimeoutError

from ...api.v1.schemas.task import TaskStatusResponse
from ...celery_app import celery_app
from ...core.exceptions import AppException


def get_task_status(task_id: str) -> TaskStatusResponse:
    backend = celery_app.backend
    if backend is None or isinstance(backend, DisabledBackend):
        raise AppException("Хранилище результатов Celery не настроено", status_code=503)

    try:
        meta = backend.get_task_meta(task_id)
    except (RedisConnectionError, RedisTimeoutError) as exc:
        raise AppException("Хранилище результатов Celery недоступно", status_code=503) from exc

    status = meta["status"]
    result = meta["result"]

    if status in ("PROGRESS", "SUCCESS"):
        return TaskStatusResponse(task_id=task_id, status=status, result=result)
    if status in ("FAILURE", "REVOKED"):
        return TaskStatusResponse(task_id=task_id, status="FAILURE", result=str(result))
    return TaskStatusResponse(task_id=task_id, status="PENDING", result=None)
