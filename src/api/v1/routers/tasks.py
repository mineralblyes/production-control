from fastapi import APIRouter

from ....domain.services.task_service import get_task_status
from ..schemas.task import TaskStatusResponse


router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("/{task_id}", response_model=TaskStatusResponse)
def read_task_status(task_id: str) -> TaskStatusResponse:
    return get_task_status(task_id)
