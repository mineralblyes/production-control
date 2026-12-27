from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError

from src.core.exceptions import AppException
from src.domain.services import task_service


@pytest.mark.parametrize(
    ("celery_status", "celery_result", "expected_status", "expected_result"),
    [
        ("PENDING", None, "PENDING", None),
        ("RETRY", OSError("temporary"), "PENDING", None),
        (
            "PROGRESS",
            {"current": 450, "total": 1000, "progress": 45},
            "PROGRESS",
            {"current": 450, "total": 1000, "progress": 45},
        ),
        ("SUCCESS", {"created": 12}, "SUCCESS", {"created": 12}),
        ("FAILURE", ValueError("invalid input"), "FAILURE", "invalid input"),
        ("REVOKED", "cancelled", "FAILURE", "cancelled"),
    ],
)
def test_task_status_maps_celery_results(
    monkeypatch,
    celery_status,
    celery_result,
    expected_status,
    expected_result,
):
    backend = Mock()
    backend.get_task_meta.return_value = {
        "status": celery_status,
        "result": celery_result,
    }
    monkeypatch.setattr(task_service, "celery_app", SimpleNamespace(backend=backend))

    result = task_service.get_task_status("job-123")

    assert result.model_dump() == {
        "task_id": "job-123",
        "status": expected_status,
        "result": expected_result,
    }
    backend.get_task_meta.assert_called_once_with("job-123")


@pytest.mark.parametrize(
    "backend",
    [None, SimpleNamespace(get_task_meta=Mock(side_effect=ConnectionError("offline")))],
    ids=["unconfigured", "connection-error"],
)
def test_task_status_reports_an_unavailable_result_backend(monkeypatch, backend):
    monkeypatch.setattr(task_service, "celery_app", SimpleNamespace(backend=backend))

    with pytest.raises(AppException) as error:
        task_service.get_task_status("job-123")

    assert (error.value.status_code, error.value.code) == (503, "service_unavailable")
