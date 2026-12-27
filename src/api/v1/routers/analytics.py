from typing import Annotated

from fastapi import APIRouter, Depends

from ....core.dependencies import get_batch_repository
from ....data.repositories.batch_repository import BatchRepository
from ....domain.services.analytics_service import compare_batches, get_dashboard
from ..schemas.batch import BatchComparisonRequest, BatchComparisonResponse

router = APIRouter(prefix="/analytics", tags=["Аналитика"])


@router.get("/dashboard")
async def read_dashboard(
    repository: Annotated[BatchRepository, Depends(get_batch_repository)],
) -> dict:
    return await get_dashboard(repository)


@router.post("/compare-batches")
async def read_batch_comparison(
    data: BatchComparisonRequest,
    repository: Annotated[BatchRepository, Depends(get_batch_repository)],
) -> BatchComparisonResponse:
    return await compare_batches(repository, data.batch_ids)
