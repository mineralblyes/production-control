from datetime import datetime, timezone
from sqlalchemy import Integer, String, DateTime, Boolean, JSON, CheckConstraint, ForeignKey
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column
from ...core.database import Base



class WebhookSubscription(Base):
    """ORM-модель webhook-подписки"""

    __tablename__ = "webhook_subscriptions"
    __table_args__ = (
    CheckConstraint("retry_count BETWEEN 0 AND 10", name="check_retry_count"),
    CheckConstraint("timeout BETWEEN 1 AND 30", name="check_timeout"),
    )

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(
        String(300),
        nullable=False,
        index=True,
    )
    events: Mapped[list[str]] = mapped_column(
        ARRAY(String()),
        nullable=False,
        index=True,
    )
    secret_key: Mapped[str] = mapped_column(
        String(),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean(),
        default = True,
        nullable=False,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(
        Integer(),
        default = 3,
        nullable=False,
        index=True,
    )
    timeout: Mapped[int] = mapped_column(
        Integer(),
        default = 10,
        nullable=False,
        index=True,
    )


    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )





class WebhookDelivery(Base):
    """ORM-модель доставки webhook-подписки"""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'success', 'failed')", name="check_status"),
    )

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("webhook_subscriptions.id"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(
        String(),
        index=True,
    )
    payload: Mapped[dict[str, object]] = mapped_column(
        JSON(),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(),
        nullable=False,
        index=True,
    )
    attempts: Mapped[int] = mapped_column(
        Integer(),
        default = 0,
        index=True,
    )
    response_status: Mapped[int | None] = mapped_column(
        Integer(),
        index=True,
    )
    response_body: Mapped[str | None] = mapped_column(
        String(2000),
    )
    error_message: Mapped[str | None] = mapped_column(
        String(),
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )