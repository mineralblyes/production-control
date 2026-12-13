from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock

import pytest
from pydantic import HttpUrl

from src.api.v1.schemas.common import PaginationParams
from src.api.v1.schemas.webhook import WebhookCreate, WebhookUpdate
from src.core.config import settings
from src.core.exceptions import AppException
from src.data.models.webhook import WebhookDelivery, WebhookSubscription
from src.data.repositories.webhook_repository import WebhookRepository
from src.domain.services.webhook_service import WebhookService

WEBHOOK_URL = "https://webhook.example.test/events"
CREATED_AT = datetime(2024, 1, 1, tzinfo=UTC)


@pytest.fixture
def repository():
    repository = Mock(spec=WebhookRepository)
    repository.session = MagicMock()
    return repository


@pytest.fixture
def subscription(repository):
    subscription = WebhookSubscription(
        id=3,
        url=WEBHOOK_URL,
        events=["batch_closed"],
        secret_key="signing-key",
        is_active=True,
        retry_count=3,
        timeout=10,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )
    repository.add_subscription.return_value = subscription
    repository.find_subscription.return_value = subscription
    repository.list_subscriptions.return_value = [subscription]
    return subscription


@pytest.mark.asyncio
async def test_create_and_list_subscriptions_hide_the_signing_key(
    monkeypatch,
    repository,
    subscription,
):
    monkeypatch.setattr(settings, "webhook_allowed_urls", [HttpUrl(WEBHOOK_URL)])
    service = WebhookService(repository)
    data = WebhookCreate(
        url=WEBHOOK_URL, events=["batch_closed"], secret_key="signing-key"
    )

    created = await service.create(data)
    listed = await service.list_subscriptions()

    assert listed == [created]
    assert created.id == subscription.id
    assert created.events == ["batch_closed"]
    assert created.is_active is True
    assert "secret_key" not in created.model_dump()
    repository.add_subscription.assert_awaited_once_with(
        {
            "url": WEBHOOK_URL,
            "events": ["batch_closed"],
            "secret_key": "signing-key",
        }
    )


@pytest.mark.asyncio
async def test_patch_deactivates_subscription_and_preserves_other_fields(
    repository, subscription
):
    result = await WebhookService(repository).update(3, WebhookUpdate(is_active=False))

    assert result.is_active is False
    assert result.events == ["batch_closed"]
    assert result.url == WEBHOOK_URL
    assert subscription.secret_key == "signing-key"


@pytest.mark.asyncio
async def test_delete_removes_the_requested_subscription(repository, subscription):
    await WebhookService(repository).delete(3)

    repository.delete_subscription.assert_awaited_once_with(subscription)


@pytest.mark.asyncio
async def test_delete_reports_missing_subscription(repository):
    repository.find_subscription.return_value = None

    with pytest.raises(AppException) as error:
        await WebhookService(repository).delete(45)

    assert (error.value.status_code, error.value.code) == (404, "webhook_not_found")
    repository.delete_subscription.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_event_persists_the_payload_with_a_utc_timestamp(repository):
    repository.create_deliveries.return_value = [10, 11]
    occurred_at = datetime(2024, 1, 30, 23, tzinfo=timezone(timedelta(hours=3)))
    data: dict[str, object] = {
        "id": 123,
        "batch_number": 22222,
        "closed_at": "2024-01-30T20:00:00Z",
        "statistics": {
            "total_products": 1000,
            "aggregated": 850,
            "aggregation_rate": 85.0,
        },
    }

    delivery_ids = await WebhookService(repository).record_event(
        "batch_closed", data, occurred_at=occurred_at
    )

    assert delivery_ids == [10, 11]
    repository.create_deliveries.assert_awaited_once_with(
        "batch_closed",
        {"event": "batch_closed", "data": data, "timestamp": "2024-01-30T20:00:00Z"},
    )


@pytest.mark.asyncio
async def test_list_deliveries_returns_page_metadata_and_payload(
    repository, subscription
):
    delivery = WebhookDelivery(
        id=7,
        subscription_id=subscription.id,
        event_type="batch_closed",
        payload={"event": "batch_closed", "data": {"id": 123}},
        status="success",
        attempts=1,
        response_status=204,
        created_at=CREATED_AT,
        delivered_at=CREATED_AT,
    )
    repository.list_deliveries.return_value = ([delivery], 5)

    result = await WebhookService(repository).list_deliveries(
        subscription.id, PaginationParams(offset=2, limit=1)
    )

    assert (result.total, result.offset, result.limit) == (5, 2, 1)
    assert len(result.items) == 1
    assert result.items[0].payload == {"event": "batch_closed", "data": {"id": 123}}
    assert result.items[0].response_status == 204
    repository.list_deliveries.assert_awaited_once_with(
        subscription.id, offset=2, limit=1
    )
