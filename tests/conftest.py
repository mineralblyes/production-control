import os
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Settings are created at import time. Point external dependencies at test addresses.
with patch.dict(
    os.environ,
    {
        "ENVIRONMENT": "development",
        "DEBUG": "false",
        "API_V1_PREFIX": "/api/v1",
        "DATABASE_URL": "postgresql+asyncpg://test:test@127.0.0.1:1/test",
        "REDIS_URL": "redis://127.0.0.1:1/0",
        "CELERY_BROKER_URL": "memory://",
        "CELERY_RESULT_BACKEND": "cache+memory://",
        "MINIO_ENDPOINT": "127.0.0.1:1",
        "MINIO_PUBLIC_ENDPOINT": "127.0.0.1:1",
        "MINIO_ACCESS_KEY": "test-access-key",
        "MINIO_SECRET_KEY": "test-secret-key",
        "WEBHOOK_ALLOWED_URLS": "[]",
    },
):
    from src.main import app as application


@pytest.fixture
def app():
    return application


@pytest_asyncio.fixture
async def client(app):
    # The application lifespan opens a PostgreSQL connection at startup.
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        yield client
