from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_api_key: SecretStr = SecretStr("")
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_timeout: float = Field(default=20, gt=0)
    llm_max_tokens: int = Field(default=2048, gt=0)
    llm_max_retries: int = Field(default=2, ge=0)
    llm_max_calls: int = Field(default=6, gt=0)

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )
    
    app_title: str = "Production Control API"
    app_description: str = "REST API управления производством"
    app_version: str = "1.0.0"
    environment: Literal["development", "staging", "production"]
    debug: bool
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    docs_url: str = "/docs"
    redoc_url: str = "/redoc"
    cors_origins: list[str] = ["*"]

    DATABASE_URL: str
    database_pool_size: int = 10
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    webhook_allowed_urls: list[HttpUrl] = Field(default_factory=list)

    minio_endpoint: str = "localhost:9000"
    minio_public_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_secure: bool = False
    minio_public_secure: bool = False
    minio_bucket_reports: str = "reports"
    minio_bucket_exports: str = "exports"
    minio_bucket_imports: str = "imports"

    @property
    def minio_buckets(self) -> tuple[str, str, str]:
        return self.minio_bucket_reports, self.minio_bucket_exports, self.minio_bucket_imports

    def check_webhook_url(self, url: HttpUrl) -> None:
        if url.scheme != "https" and self.environment != "development":
            raise ValueError("Webhook URL должен использовать HTTPS")

        if url.username is not None or url.password is not None:
            raise ValueError("Webhook URL не должен содержать учётные данные")

        if len(str(url)) > 300:
            raise ValueError("Webhook URL должен содержать не более 300 символов")

        if url not in self.webhook_allowed_urls:
            raise ValueError("Webhook URL отсутствует в списке разрешённых")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
