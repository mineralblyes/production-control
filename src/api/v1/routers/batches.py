from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, UploadFile

from ....core.dependencies import (
    get_batch_service,
    get_file_task_service,
    get_product_service,
)
from ....domain.services.batch_service import BatchService
from ....domain.services.file_task_service import FileTaskService
from ....domain.services.product_service import ProductService
from ....tasks.webhooks import enqueue_webhook_deliveries
from ..schemas.batch import (
    BatchCreate,
    BatchCreateResponse,
    BatchDetail,
    BatchExportRequest,
    BatchListItem,
    BatchListParams,
    BatchReportRequest,
    BatchStatistics,
    BatchUpdate,
)
from ..schemas.common import PaginatedResponse
from ..schemas.product import ProductAggregate, ProductAggregateAsync, ProductRead
from ..schemas.task import TaskAcceptedResponse

router = APIRouter(prefix="/batches", tags=["batches"])






@router.post(
    "",
    response_model = BatchCreateResponse,
    status_code = 201,
    summary = "Создание партий",
    description = "Создаёт партии из списка сменных заданий учётной системы. Созданные партии возвращает в created, повторные — в skipped.",
)
async def create_batch(
    batches: list[BatchCreate],
    service: Annotated[BatchService, Depends(get_batch_service)],
    ):
    return await service.create_batch(batches)






@router.get(
    "",
    response_model = PaginatedResponse[BatchListItem],
    summary = "Список партий",
    description = "Возвращает партии с фильтрацией и пагинацией. Сортирует список от новых партий к старым.",
)
async def get_batches(
    filters: Annotated[BatchListParams, Query()],
    service: Annotated[BatchService, Depends(get_batch_service)],
) -> PaginatedResponse[BatchListItem]:
    return await service.get_batches(filters)






@router.post("/import", response_model=TaskAcceptedResponse, status_code=202)
async def import_batches(
    file: UploadFile,
    service: Annotated[FileTaskService, Depends(get_file_task_service)],
) -> TaskAcceptedResponse:
    return await service.submit_import(file)


@router.post("/{batch_id}/reports", response_model=TaskAcceptedResponse, status_code=202)
async def create_batch_report(
    batch_id: int,
    data: BatchReportRequest,
    service: Annotated[FileTaskService, Depends(get_file_task_service)],
) -> TaskAcceptedResponse:
    return await service.submit_report(batch_id, data)


@router.post("/export", response_model=TaskAcceptedResponse, status_code=202)
async def export_batches(
    data: BatchExportRequest,
    service: Annotated[FileTaskService, Depends(get_file_task_service)],
) -> TaskAcceptedResponse:
    return await service.submit_export(data)


@router.get(
    "/{batch_id}",
    response_model = BatchDetail,
    summary = "Данные партии",
    description = "Возвращает поля партии, её рабочий центр и список продукции. Если партия не найдена, отвечает 404.",
)
async def get_batch(
    batch_id: int,
    service: Annotated[BatchService, Depends(get_batch_service)],
) -> BatchDetail:
    return await service.get_batch(batch_id)


@router.get("/{batch_id}/statistics", response_model=BatchStatistics)
async def get_batch_statistics(
    batch_id: int,
    service: Annotated[BatchService, Depends(get_batch_service)],
) -> BatchStatistics:
    return await service.get_batch_statistics(batch_id)





@router.patch(
    "/{batch_id}",
    response_model = BatchDetail,
    summary = "Изменение партии",
    description = "Изменяет поля партии, кроме ID, номера и даты. При закрытии устанавливает closed_at, при повторном открытии сбрасывает его.",
)
async def update_batch(
    batch_id: int,
    data: BatchUpdate,
    service: Annotated[BatchService, Depends(get_batch_service)],
) -> BatchDetail:
    return await service.update_batch(batch_id, data)






@router.post("/{batch_id}/aggregate", response_model=ProductRead)
async def aggregate_product(
    batch_id: int,
    data: ProductAggregate,
    background_tasks: BackgroundTasks,
    service: Annotated[ProductService, Depends(get_product_service)],
) -> ProductRead:
    product, delivery_ids = await service.aggregate_product(batch_id, data.unique_code)
    if delivery_ids:
        background_tasks.add_task(enqueue_webhook_deliveries, delivery_ids)
    return product


@router.post("/{batch_id}/aggregate-async", response_model=TaskAcceptedResponse, status_code=202)
async def aggregate_products_async(
    batch_id: int,
    data: ProductAggregateAsync,
    service: Annotated[ProductService, Depends(get_product_service)],
) -> TaskAcceptedResponse:
    return await service.submit_aggregation(batch_id, data.unique_codes)
