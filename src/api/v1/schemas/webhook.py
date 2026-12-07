from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    SecretStr,
    field_validator,
    model_validator,
)

from ....core.config import settings

WebhookEvent = Literal[
    "batch_created",
    "batch_updated",
    "batch_closed",
    "product_aggregated",
    "report_generated",
    "import_completed",
]
WebhookEvents = Annotated[list[WebhookEvent], Field(min_length=1)]
RetryCount = Annotated[int, Field(strict=True, ge=0, le=10)]
WebhookTimeout = Annotated[int, Field(strict=True, ge=1, le=30)]


class WebhookWrite(BaseModel):
    model_config = {"extra": "forbid"}

    @field_validator("url", check_fields=False)
    @classmethod
    def validate_url(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is not None:
            settings.check_webhook_url(url)
        return url


    @field_validator("secret_key", check_fields=False)
    @classmethod
    def validate_secret(cls, secret_key: SecretStr | None) -> SecretStr | None:
        if secret_key is not None:
            value = secret_key.get_secret_value()
            if not value.strip() or "\0" in value:
                raise ValueError("Некорректный ключ подписи")
        return secret_key

    def storage_values(self) -> dict[str, object]:
        values = self.model_dump(exclude_unset=True)
        url = values.get("url")
        secret_key = values.get("secret_key")

        if isinstance(url, HttpUrl):
            values["url"] = str(url)

        if isinstance(secret_key, SecretStr):
            values["secret_key"] = secret_key.get_secret_value()

        return values


class WebhookCreate(WebhookWrite):
    url: HttpUrl
    events: WebhookEvents
    secret_key: SecretStr
    retry_count: RetryCount = 3
    timeout: WebhookTimeout = 10


class WebhookUpdate(WebhookWrite):
    url: HttpUrl | None = None
    events: WebhookEvents | None = None
    secret_key: SecretStr | None = None
    retry_count: RetryCount | None = None
    timeout: WebhookTimeout | None = None
    is_active: Annotated[bool, Field(strict=True)] | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} не может быть null")
                
        return self


class WebhookRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    url: str
    events: list[str]
    is_active: bool
    retry_count: int
    timeout: int
    created_at: datetime
    updated_at: datetime


class WebhookDeliveryRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    subscription_id: int
    event_type: str
    payload: dict[str, object]
    status: str
    attempts: int
    response_status: int | None
    response_body: str | None
    error_message: str | None
    created_at: datetime
    delivered_at: datetime | None
