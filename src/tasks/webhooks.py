import asyncio
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import HttpUrl, ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError

from ..celery_app import celery_app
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


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _post_webhook(
    url: str,
    secret_key: str,
    event_type: str,
    delivery_id: int,
    payload: dict,
    timeout: int,
):
    try:
        destination = HttpUrl(url)
        settings.check_webhook_url(destination)

    except ValidationError:
        return False, None, None, "Некорректный webhook URL"

    except ValueError as exc:
        return False, None, None, str(exc)

    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    
    signature = hmac.new(secret_key.encode("utf-8"), body, hashlib.sha256).hexdigest()
    request = Request(
        str(destination),
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Signature": f"sha256={signature}",
            "X-Event": event_type,
            "X-Delivery-Id": str(delivery_id),
        },
        method="POST",
    )
    try:
        with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            success = 200 <= response.status < 300
            return (
                success,
                response.status,
                response.read(8000).decode("utf-8", errors="replace")[:2000],
                None if success else f"HTTP {response.status}",
            )
    except HTTPError as exc:
        return (
            False,
            exc.code,
            exc.read(8000).decode("utf-8", errors="replace")[:2000],
            str(exc),
        )
    except (URLError, TimeoutError, OSError, ValueError) as exc:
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
            if (
                not subscription.is_active
                or delivery.status == "success"
                or (delivery.attempts or 0) > subscription.retry_count
            ):
                return None
            if delivery.status == "failed":
                retry_at = delivery.updated_at + timedelta(seconds=_retry_delay(delivery.attempts))
                if datetime.now(UTC) < retry_at:
                    return None
            success, status, body, error = await asyncio.to_thread(
                _post_webhook,
                subscription.url,
                subscription.secret_key,
                delivery.event_type,
                delivery.id,
                delivery.payload,
                subscription.timeout,
            )
            delivery.attempts = (delivery.attempts or 0) + 1
            delivery.status = "success" if success else "failed"
            delivery.response_status = status
            delivery.response_body = body
            delivery.error_message = error
            if success:
                delivery.delivered_at = datetime.now(UTC)
            return delivery.attempts, subscription.retry_count, success
    finally:
        await dispose_engine()


@celery_app.task(
    bind=True,
    name="send_webhook_delivery",
    autoretry_for=(OSError, SQLAlchemyError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def send_webhook_delivery(self, delivery_id: int):
    result = asyncio.run(_deliver(delivery_id))
    if result is None:
        return
    attempts, retry_count, success = result
    if not success and attempts <= retry_count:
        raise self.retry(countdown=_retry_delay(attempts), max_retries=retry_count)


async def _retryable_delivery_ids():
    try:
        cutoff = datetime.now(UTC) - timedelta(minutes=15)
        async with async_session_maker() as session:
            result = await session.scalars(
                select(WebhookDelivery.id)
                .join(WebhookSubscription, WebhookDelivery.subscription_id == WebhookSubscription.id)
                .where(
                    WebhookSubscription.is_active.is_(True),
                    WebhookDelivery.updated_at <= cutoff,
                    or_(
                        and_(WebhookDelivery.status == "pending", WebhookDelivery.attempts == 0),
                        and_(
                            WebhookDelivery.status == "failed",
                            WebhookDelivery.attempts <= WebhookSubscription.retry_count,
                        ),
                    ),
                )
            )
            return list(result)
    finally:
        await dispose_engine()


@celery_app.task(
    name="retry_failed_webhooks",
    autoretry_for=(OSError, SQLAlchemyError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def retry_failed_webhooks():
    for delivery_id in asyncio.run(_retryable_delivery_ids()):
        send_webhook_delivery.delay(delivery_id)
