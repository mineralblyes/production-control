import hashlib
import hmac
import json
from unittest.mock import Mock, call

import httpx
import pytest
from pydantic import HttpUrl
from redis.exceptions import RedisError

from src.celery_app import celery_app, report_task_progress
from src.tasks import webhooks


def test_periodic_tasks_are_registered_with_expected_schedule():
    celery_app.loader.import_default_modules()
    entries = {
        entry["task"]: entry["schedule"]
        for entry in celery_app.conf.beat_schedule.values()
    }

    assert set(entries) == {
        "auto_close_expired_batches",
        "cleanup_old_files",
        "update_cached_statistics",
        "retry_failed_webhooks",
    }
    assert set(entries) <= set(celery_app.tasks)
    close, cleanup = entries["auto_close_expired_batches"], entries["cleanup_old_files"]
    assert (close.hour, close.minute) == ({1}, {0})
    assert (cleanup.hour, cleanup.minute) == ({2}, {0})
    assert entries["update_cached_statistics"] == 300
    assert entries["retry_failed_webhooks"] == 900


def test_progress_uses_percent_and_survives_unavailable_backend():
    task = Mock()
    report_task_progress(task, 1, 4)
    task.update_state.assert_called_once_with(
        state="PROGRESS", meta={"current": 1, "total": 4, "progress": 25}
    )
    task.update_state.side_effect = RedisError("unavailable")
    report_task_progress(task, 0, 0)
    assert task.update_state.call_args.kwargs["meta"]["progress"] == 0


@pytest.mark.asyncio
async def test_enqueue_continues_after_one_failed_delivery(monkeypatch):
    delay = Mock(side_effect=[RuntimeError("queue error"), None])
    monkeypatch.setattr(webhooks.send_webhook_delivery, "delay", delay)

    await webhooks.enqueue_webhook_deliveries([11, 12])

    assert delay.call_args_list == [call(11), call(12)]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [204, 503])
async def test_webhook_signs_exact_request_body(monkeypatch, status):
    url = "https://recipient.example/hook"
    payload: dict[str, object] = {"event": "batch_created", "data": {"name": "Партия"}}
    monkeypatch.setattr(webhooks.settings, "webhook_allowed_urls", [HttpUrl(url)])

    def handle(request):
        assert request.method == "POST"
        assert str(request.url) == url
        assert json.loads(request.content) == payload
        signature = hmac.new(
            b"test-secret", request.content, hashlib.sha256
        ).hexdigest()
        assert request.headers["X-Signature"] == f"sha256={signature}"
        assert request.headers["X-Event"] == "batch_created"
        assert request.headers["X-Delivery-Id"] == "7"
        return httpx.Response(status)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(webhooks.httpx, "AsyncClient", lambda **kwargs: client)

    result = await webhooks._post_webhook(
        url, "test-secret", "batch_created", 7, payload, 2
    )

    assert result == (status == 204, status, "", None if status == 204 else "HTTP 503")
