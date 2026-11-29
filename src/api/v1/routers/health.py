from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ..schemas.common import HealthCheckResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "/",
    response_model=HealthCheckResponse,
    summary="Health Check",
    description="Проверить подключение сервиса",
)

async def health_check(db):
    try:
        await db.execute(text("SELECT 1"))
        db_status = "connected"
    except SQLAlchemyError:
        db_status = "disconnected"

    return HealthCheckResponse(
        status="healthy",
        database=db_status,
    )
