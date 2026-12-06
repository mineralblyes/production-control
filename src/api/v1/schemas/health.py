from pydantic import BaseModel


class HealthCheckResponse(BaseModel):
    """Схема для health check"""
    status: str = "healthy"