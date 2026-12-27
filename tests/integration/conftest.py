from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from src.core import cache
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.webhook_repository import WebhookRepository


@pytest.fixture
def batch_repository():
    repository = Mock(spec=BatchRepository)
    repository.session = MagicMock()
    return repository


@pytest.fixture
def webhook_repository():
    repository = Mock(spec=WebhookRepository)
    repository.session = MagicMock()
    repository.create_deliveries.return_value = []
    return repository


@pytest.fixture
def redis_pipeline(monkeypatch):
    pipeline = MagicMock()
    pipeline.watch = AsyncMock()
    pipeline.get = AsyncMock(return_value=None)
    pipeline.execute = AsyncMock()
    redis = MagicMock()
    redis.__aenter__.return_value = redis
    redis.pipeline.return_value.__aenter__.return_value = pipeline
    monkeypatch.setattr(cache, "_redis", lambda: redis)
    return pipeline
