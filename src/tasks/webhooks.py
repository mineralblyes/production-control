import asyncio
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
from kombu.exceptions import OperationalError
from pydantic import HttpUrl, ValidationError
from redis.exceptions import RedisError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError

from ..celery_app import celery_app, report_task_progress
from ..core.config import settings
from ..core.database import async_session_maker, dispose_engine
from ..data.models.webhook import WebhookDelivery, WebhookSubscription

logger = logging.getLogger(__name__)


async def enqueue_webhook_deliveries(delivery_ids: list[int]) -> None:
    for delivery_id in delivery_ids:
        try:
            await asyncio.to_thread(send_webhook_delivery.delay, delivery_id)
        except Exception:
            logger.exception("Не удалось поставить webhook-доставку %s в очередь", delivery_id)


async def _post_webhook(
    url: str,
    secret_key: str,
    event_type: str,
    delivery_id: int,
    payload: dict[str, object],
    timeout: int,
) -> tuple[bool, int | None, str | None, str | None]:
    try:
        destination = HttpUrl(url)
        settings.check_webhook_url(destination)

    except ValidationError:
        return False, None, None, "Некорректный webhook URL"

    except ValueError as exc:
        return False, None, None, str(exc)

    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(secret_key.encode("utf-8"), body, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Signature": f"sha256={signature}",
        "X-Event": event_type,
        "X-Delivery-Id": str(delivery_id),
    }
    try:
        async with (
            asyncio.timeout(timeout),
            httpx.AsyncClient(timeout=timeout) as client,
            client.stream(
                "POST",
                str(destination),
                content=body,
                headers=headers,
            ) as response,
        ):
            response_body = bytearray()
            async for chunk in response.aiter_bytes():
                response_body.extend(chunk[: 8000 - len(response_body)])
                if len(response_body) == 8000:
                    break
            status = response.status_code
        success = 200 <= status < 300
        return (
            success,
            status,
            response_body.decode("utf-8", errors="replace").replace("\x00", "�")[:2000],
            None if success else f"HTTP {status}",
        )
    except (TimeoutError, httpx.TimeoutException):
        return False, None, None, "Превышен таймаут webhook"
    except httpx.RequestError as exc:
        return False, None, None, str(exc)


def _retry_delay(attempts: int) -> int:
    return 60 * 2 ** (max(attempts, 1) - 1)


async def _deliver(delivery_id: int):
    try:
        async with async_session_maker() as session, session.begin():
            result = await session.execute(
                select(WebhookDelivery, WebhookSubscription)
                .join(
                    WebhookSubscription,
                    WebhookDelivery.subscription_id == WebhookSubscription.id,
                )
                .where(WebhookDelivery.id == delivery_id)
                .with_for_update(of=WebhookDelivery)
            )
            row = result.one_or_none()
            if row is None:
                return None
            delivery, subscription = row
            if not subscription.is_active or delivery.status == "success":
                return None
            max_attempts = max(1, subscription.retry_count)
            if delivery.attempts >= max_attempts:
                delivery.status = "failed"
                return None
            if delivery.attempts:
                retry_at = delivery.updated_at + timedelta(seconds=_retry_delay(delivery.attempts))
                if datetime.now(UTC) < retry_at:
                    return None
            success, status, body, error = await _post_webhook(
                subscription.url,
                subscription.secret_key,
                delivery.event_type,
                delivery.id,
                delivery.payload,
                subscription.timeout,
            )
            delivery.attempts += 1
            if success:
                delivery.status = "success"
                delivery.delivered_at = datetime.now(UTC)
            elif delivery.attempts >= max_attempts:
                delivery.status = "failed"
            else:
                delivery.status = "pending"
            delivery.response_status = status
            delivery.response_body = body
            delivery.error_message = error
            return delivery.attempts, max_attempts, success
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="send_webhook_delivery",
    autoretry_for=(OSError, SQLAlchemyError, RedisError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def send_webhook_delivery(self, delivery_id: int):
    report_task_progress(self, 0, 1)
    result = asyncio.run(_deliver(delivery_id))
    if result is None:
        return
    attempts, max_attempts, success = result
    if not success and attempts < max_attempts:
        raise self.retry(countdown=_retry_delay(attempts), max_retries=max_attempts - 1)


async def _retryable_delivery_ids():
    try:
        cutoff = datetime.now(UTC) - timedelta(minutes=15)
        async with async_session_maker() as session:
            result = await session.scalars(
                select(WebhookDelivery.id)
                .join(WebhookSubscription, WebhookDelivery.subscription_id == WebhookSubscription.id)
                .where(
                    WebhookSubscription.is_active.is_(True),
                    or_(
                        WebhookDelivery.attempts == 0,
                        WebhookDelivery.attempts < WebhookSubscription.retry_count,
                    ),
                    or_(
                        WebhookDelivery.status == "failed",
                        and_(
                            WebhookDelivery.status == "pending",
                            WebhookDelivery.updated_at <= cutoff,
                        ),
                    ),
                )
            )
            return list(result)
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="retry_failed_webhooks",
    autoretry_for=(OSError, SQLAlchemyError, RedisError, OperationalError),
    retry_backoff=True,
    retry_jitter=False,
    retry_kwargs={"max_retries": 3},
)
def retry_failed_webhooks(self):
    report_task_progress(self, 0, 0)
    delivery_ids = asyncio.run(_retryable_delivery_ids())

    for current, delivery_id in enumerate(delivery_ids, 1):
        send_webhook_delivery.delay(delivery_id)
        report_task_progress(self, current, len(delivery_ids))
