from datetime import datetime, timezone
from sqlalchemy import Integer, String, DateTime, ForeignKey, Boolean, Index
from sqlalchemy.orm import Mapped, mapped_column
from ...core.database import Base



class Product(Base):
    """ORM-модель продукции"""

    __tablename__ = "products"
    __table_args__ = (
        Index("ix_products_batch_id_is_aggregated", "batch_id", "is_aggregated"),
    )

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        nullable=False,
        index=True,
    )
    unique_code: Mapped[str] = mapped_column(
        String(200),
        unique = True,
        nullable=False,
        index=True,
    )
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("batches.id"),
        nullable=False,
        index=True,
    )
    is_aggregated: Mapped[bool] = mapped_column(
        Boolean(),
        default = False,
        nullable=False,
        index=True,
    )
    aggregated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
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

