from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.webhook import WebhookDelivery, WebhookSubscription


class WebhookRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_deliveries(self, event_type: str, payload: dict) -> list[int]:
        subscriptions = await self.session.scalars(
            select(WebhookSubscription).where(
                WebhookSubscription.is_active.is_(True),
                WebhookSubscription.events.contains([event_type]),
            )
        )
        deliveries = [
            WebhookDelivery(
                subscription_id=subscription.id,
                event_type=event_type,
                payload=payload,
                status="pending",
                attempts=0,
            )
            for subscription in subscriptions
        ]
        self.session.add_all(deliveries)
        if deliveries:
            await self.session.flush()
        return [delivery.id for delivery in deliveries]
