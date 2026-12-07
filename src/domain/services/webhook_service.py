from datetime import UTC, datetime

from ...api.v1.schemas.pagination import PaginatedResponse, PaginationParams
from ...api.v1.schemas.webhook import (
    WebhookCreate,
    WebhookDeliveryRead,
    WebhookEvent,
    WebhookRead,
    WebhookUpdate,
)
from ...core.exceptions import AppException
from ...data.models.webhook import WebhookSubscription
from ...data.repositories.webhook_repository import WebhookRepository


class WebhookService:
    def __init__(self, repository: WebhookRepository):
        self.repository = repository

    async def record_event(
        self,
        event: WebhookEvent,
        data: dict[str, object],
        *,
        occurred_at: datetime,
    ) -> list[int]:
        return await self.repository.create_deliveries(
            event,
            {
                "event": event,
                "data": data,
                "timestamp": occurred_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            },
        )

    async def create(self, data: WebhookCreate) -> WebhookRead:
        async with self.repository.session.begin():
            subscription = await self.repository.add_subscription(data.storage_values())
        return WebhookRead.model_validate(subscription)



    async def list_subscriptions(self) -> list[WebhookRead]:
        return [
            WebhookRead.model_validate(subscription)
            for subscription in await self.repository.list_subscriptions()
        ]



    async def update(self, id: int, data: WebhookUpdate) -> WebhookRead:
        async with self.repository.session.begin():
            subscription = await self._get_subscription(id, for_update=True)
            for field, value in data.storage_values().items():
                setattr(subscription, field, value)
        return WebhookRead.model_validate(subscription)



    async def delete(self, id: int) -> None:
        async with self.repository.session.begin():
            subscription = await self._get_subscription(id, for_update=True)
            await self.repository.delete_subscription(subscription)



    async def list_deliveries(
        self,
        id: int,
        pagination: PaginationParams
        ) -> PaginatedResponse[WebhookDeliveryRead]:
        
        await self._get_subscription(id)
        deliveries, total = await self.repository.list_deliveries(
            id, offset=pagination.offset, limit=pagination.limit
        )
        return PaginatedResponse[WebhookDeliveryRead](
            items=[
                WebhookDeliveryRead.model_validate(delivery) for delivery in deliveries
            ],
            total=total,
            offset=pagination.offset,
            limit=pagination.limit,
        )



    async def _get_subscription(
        self, id: int, *, for_update: bool = False
    ) -> WebhookSubscription:
        subscription = await self.repository.find_subscription(
            id, for_update=for_update
        )
        if subscription is None:
            raise AppException("Webhook-подписка не найдена", 404, "webhook_not_found")
        return subscription
