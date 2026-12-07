from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from ....core.dependencies import get_webhook_service
from ....domain.services.webhook_service import WebhookService
from ..schemas.pagination import PaginatedResponse, PaginationParams
from ..schemas.webhook import (
    WebhookCreate,
    WebhookDeliveryRead,
    WebhookRead,
    WebhookUpdate,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
Service = Annotated[WebhookService, Depends(get_webhook_service)]


@router.post("", status_code=201)
async def create_webhook(data: WebhookCreate, service: Service) -> WebhookRead:
    return await service.create(data)


@router.get("")
async def list_webhooks(service: Service) -> list[WebhookRead]:
    return await service.list_subscriptions()


@router.patch("/{id}")
async def update_webhook(
    id: int,
    data: WebhookUpdate,
    service: Service,
) -> WebhookRead:
    return await service.update(id, data)


@router.delete("/{id}", status_code=204, response_class=Response)
async def delete_webhook(id: int, service: Service) -> Response:
    await service.delete(id)
    return Response(status_code=204)


@router.get("/{id}/deliveries")
async def list_webhook_deliveries(
    id: int,
    pagination: Annotated[PaginationParams, Query()],
    service: Service,
) -> PaginatedResponse[WebhookDeliveryRead]:
    return await service.list_deliveries(id, pagination)
