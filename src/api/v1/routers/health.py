from fastapi import APIRouter
from ..schemas.health import HealthCheckResponse



router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "/",
    response_model=HealthCheckResponse,
    summary="Health Check",
    description="Проверить подключение сервиса",
)

async def health_check():
    return HealthCheckResponse(
        status="healthy",
    )
