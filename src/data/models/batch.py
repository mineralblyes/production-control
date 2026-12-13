from datetime import date, datetime, timezone
from sqlalchemy import Integer, String, DateTime, Boolean, ForeignKey, Date, CheckConstraint, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from ...core.database import Base



class Batch(Base):
    """ORM-модель партии"""

    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint("shift_end > shift_start", name="check_batches_shift_range"),
        CheckConstraint(
            "is_closed = (closed_at IS NOT NULL)",
            name="check_batches_closed_at_matches_status",
        ),
        UniqueConstraint("batch_number", "batch_date", name="unique_batches_number_date"),
        Index("index_batches_shift_start_shift_end", "shift_start", "shift_end"),
    )

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        nullable=False,
        index=True,
    )
    is_closed: Mapped[bool] = mapped_column(
        Boolean(),
        default = False,
        nullable=False,
        index=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    task_description: Mapped[str] = mapped_column(
        String(2000),
        nullable=False,
    )
    work_center_id: Mapped[int] = mapped_column(
        ForeignKey("work_centers.id"),
        nullable=False,
        index=True,
    )
    shift: Mapped[str] = mapped_column(
        String(100),        # например, «1 смена»
        nullable=False,
        index=True,
    )
    team: Mapped[str] = mapped_column(
        String(100),        # например, «Бригада Иванова»
        nullable=False,
        index=True,
    )
    batch_number: Mapped[int] = mapped_column(
        Integer(),
        nullable=False,
        index=True,
    )
    batch_date: Mapped[date] = mapped_column(
        Date(),
        nullable=False,
        index=True,
    )
    nomenclature: Mapped[str] = mapped_column(
        String(2000),       # например, «Болт М10х50»
        nullable=False,
    )
    ekn_code: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    shift_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    shift_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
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
