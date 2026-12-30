from typing import Annotated

from fastapi import APIRouter, Depends

from ....core.dependencies import get_batch_service
from ....domain.services.agent_service import ask
from ....domain.services.batch_service import BatchService
from ..schemas.agent import AgentRequest, AgentResponse

router = APIRouter(prefix="/agent", tags=["Ассистент по производству"])


@router.post("/ask")
async def ask_agent(
    data: AgentRequest,
    service: Annotated[BatchService, Depends(get_batch_service)],
) -> AgentResponse:
    return await ask(data.question, service)
