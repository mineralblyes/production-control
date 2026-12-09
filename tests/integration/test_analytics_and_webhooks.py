from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import HttpUrl

from src.core.config import settings
from src.core.dependencies import get_batch_repository, get_webhook_service
from src.domain.services.webhook_service import WebhookService

pytestmark = pytest.mark.asyncio

ANALYTICS = "/api/v1/analytics"
WEBHOOKS = "/api/v1/webhooks"
WEBHOOK_URL = "https://example.test/events"


@pytest.fixture
def analytics_repository(
    app,
    monkeypatch,
    batch_repository,
):
    monkeypatch.setitem(
        app.dependency_overrides, get_batch_repository, lambda: batch_repository
    )
    return batch_repository


@pytest.fixture
def webhook_api(
    app,
    monkeypatch,
    webhook_repository,
):
    service = WebhookService(webhook_repository)
    monkeypatch.setitem(app.dependency_overrides, get_webhook_service, lambda: service)
    monkeypatch.setattr(settings, "webhook_allowed_urls", [HttpUrl(WEBHOOK_URL)])
    return webhook_repository


@pytest.fixture
def subscription():
    timestamp = datetime(2024, 1, 30, 5, tzinfo=UTC)
    return SimpleNamespace(
        id=7,
        url=WEBHOOK_URL,
        events=["batch_created"],
        secret_key="signing-key",
        is_active=True,
        retry_count=3,
        timeout=10,
        created_at=timestamp,
        updated_at=timestamp,
    )


async def test_dashboard_serves_aggregated_statistics(
    client,
    analytics_repository,
    redis_pipeline,
):
    analytics_repository.dashboard_groups.return_value = [
        ("Первая", 7, "RC-001", "Цех №1", 3, 1, 8, 6),
        ("Вторая", 8, "RC-002", "Цех №2", 1, 0, 4, 0),
    ]
    analytics_repository.dashboard_today.return_value = {
        "batches_created": 1,
        "batches_closed": 0,
        "products_added": 4,
        "products_aggregated": 0,
    }

    response = await client.get(f"{ANALYTICS}/dashboard")

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {
        "total_batches": 4,
        "active_batches": 3,
        "closed_batches": 1,
        "total_products": 12,
        "aggregated": 6,
        "aggregation_rate": 50.0,
    }
    assert body["today"]["batches_created"] == 1
    assert {
        shift["shift"]: shift["aggregation_rate"] for shift in body["by_shift"]
    } == {
        "Первая": 75.0,
        "Вторая": 0.0,
    }
    assert [center["identifier"] for center in body["top_work_centers"]] == [
        "RC-001",
        "RC-002",
    ]
    assert datetime.fromisoformat(body["cached_at"]).tzinfo == UTC


async def test_compare_batches_returns_items_in_request_order(
    client, analytics_repository
):
    shift = {
        "shift_start": datetime(2024, 1, 30, 5, tzinfo=UTC),
        "shift_end": datetime(2024, 1, 30, 13, tzinfo=UTC),
        "is_closed": True,
        "closed_at": datetime(2024, 1, 30, 9, tzinfo=UTC),
    }
    analytics_repository.find_statistics_by_ids.return_value = [
        (SimpleNamespace(id=1, **shift), 8, 4),
        (SimpleNamespace(id=2, **shift), 12, 12),
    ]

    response = await client.post(
        f"{ANALYTICS}/compare-batches", json={"batch_ids": [2, 1]}
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "batch_id": 2,
                "total": 12,
                "aggregated": 12,
                "aggregation_rate": 100.0,
                "duration_hours": 4.0,
                "units_per_hour": 3.0,
            },
            {
                "batch_id": 1,
                "total": 8,
                "aggregated": 4,
                "aggregation_rate": 50.0,
                "duration_hours": 4.0,
                "units_per_hour": 1.0,
            },
        ],
        "averages": {
            "total": 10.0,
            "aggregated": 8.0,
            "aggregation_rate": 75.0,
            "duration_hours": 4.0,
            "units_per_hour": 2.0,
        },
    }


@pytest.mark.parametrize("batch_ids", [[1], [1, 1], list(range(11))])
async def test_compare_batches_rejects_invalid_batch_ids(
    client,
    analytics_repository,
    batch_ids,
):
    response = await client.post(
        f"{ANALYTICS}/compare-batches", json={"batch_ids": batch_ids}
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    analytics_repository.find_statistics_by_ids.assert_not_awaited()


async def test_create_and_list_webhooks_hide_signing_key(
    client,
    webhook_api,
    subscription,
):
    webhook_api.add_subscription.return_value = subscription
    webhook_api.list_subscriptions.return_value = [subscription]

    created = await client.post(
        WEBHOOKS,
        json={
            "url": WEBHOOK_URL,
            "events": ["batch_created"],
            "secret_key": "signing-key",
        },
    )
    listed = await client.get(WEBHOOKS)

    assert created.status_code == 201
    assert listed.status_code == 200
    expected = {
        "id": 7,
        "url": WEBHOOK_URL,
        "events": ["batch_created"],
        "is_active": True,
        "retry_count": 3,
        "timeout": 10,
        "created_at": "2024-01-30T05:00:00Z",
        "updated_at": "2024-01-30T05:00:00Z",
    }
    assert created.json() == expected
    assert listed.json() == [expected]
    assert (
        webhook_api.add_subscription.await_args.args[0]["secret_key"] == "signing-key"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"events": ["unknown_event"]},
        {"url": "https://unlisted.example/events"},
        {"secret_key": " "},
    ],
)
async def test_create_webhook_rejects_invalid_subscription(
    client,
    webhook_api,
    changes,
):
    payload = {
        "url": WEBHOOK_URL,
        "events": ["batch_created"],
        "secret_key": "signing-key",
    }

    response = await client.post(WEBHOOKS, json={**payload, **changes})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    webhook_api.add_subscription.assert_not_awaited()


async def test_deactivate_webhook(
    client,
    webhook_api,
    subscription,
):
    webhook_api.find_subscription.return_value = subscription

    response = await client.patch(f"{WEBHOOKS}/7", json={"is_active": False})

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert "secret_key" not in response.json()


async def test_delete_webhook_has_empty_response(
    client,
    webhook_api,
    subscription,
):
    webhook_api.find_subscription.return_value = subscription

    response = await client.delete(f"{WEBHOOKS}/7")

    assert response.status_code == 204
    assert response.content == b""
    webhook_api.delete_subscription.assert_awaited_once_with(subscription)


async def test_list_webhook_delivery_history(
    client,
    webhook_api,
    subscription,
):
    webhook_api.find_subscription.return_value = subscription
    delivery = SimpleNamespace(
        id=17,
        subscription_id=7,
        event_type="batch_created",
        payload={"data": {"id": 3}},
        status="success",
        attempts=1,
        response_status=200,
        response_body="ok",
        error_message=None,
        created_at=subscription.created_at,
        delivered_at=subscription.created_at,
    )
    webhook_api.list_deliveries.return_value = ([delivery], 2)

    response = await client.get(
        f"{WEBHOOKS}/7/deliveries", params={"offset": 1, "limit": 1}
    )

    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("total", "offset", "limit")} == {
        "total": 2,
        "offset": 1,
        "limit": 1,
    }
    assert [(item["id"], item["status"]) for item in body["items"]] == [(17, "success")]
    webhook_api.list_deliveries.assert_awaited_once_with(7, offset=1, limit=1)


async def test_list_deliveries_for_missing_subscription(client, webhook_api):
    webhook_api.find_subscription.return_value = None

    response = await client.get(f"{WEBHOOKS}/99/deliveries")

    assert response.status_code == 404
    assert response.json()["code"] == "webhook_not_found"
    webhook_api.list_deliveries.assert_not_awaited()
