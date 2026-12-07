from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.webhook import WebhookDelivery, WebhookSubscription


class WebhookRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add_subscription(self, values: dict[str, object]) -> WebhookSubscription:
        subscription = WebhookSubscription(**values)
        self.session.add(subscription)
        await self.session.flush()
        return subscription



    async def find_subscription(self, id: int, *, for_update: bool = False)-> WebhookSubscription | None:
        if not -2_147_483_648 <= id <= 2_147_483_647:
            return None
        return await self.session.get(
            WebhookSubscription, id, with_for_update=for_update
        )



    async def list_subscriptions(self) -> list[WebhookSubscription]:
        subscriptions = await self.session.scalars(
            select(WebhookSubscription).order_by(WebhookSubscription.id.desc())
        )
        return list(subscriptions)



    async def delete_subscription(self, subscription: WebhookSubscription) -> None:
        await self.session.execute(
            delete(WebhookDelivery).where(
                WebhookDelivery.subscription_id == subscription.id
            )
        )
        await self.session.delete(subscription)




    async def list_deliveries(
        self,
        subscription_id: int,
        *,
        offset: int,
        limit: int,
    ) -> tuple[list[WebhookDelivery], int]:
        condition = WebhookDelivery.subscription_id == subscription_id
        total = (
            await self.session.scalar(
                select(func.count()).select_from(WebhookDelivery).where(condition)
            )
            or 0
        )
        if offset >= total:
            return [], total
        deliveries = await self.session.scalars(
            select(WebhookDelivery)
            .where(condition)
            .order_by(WebhookDelivery.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(deliveries), total



    async def create_deliveries(
        self, event_type: str, payload: dict[str, object]
    ) -> list[int]:
        subscriptions = await self.session.scalars(
            select(WebhookSubscription)
            .where(
                WebhookSubscription.is_active.is_(True),
                WebhookSubscription.events.contains([event_type]),
            )
            # Удаление подписки ждёт фиксации создаваемых для неё доставок.
            .with_for_update(read=True, key_share=True)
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
