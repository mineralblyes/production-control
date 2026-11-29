from datetime import datetime, timezone
from sqlalchemy import Integer, String, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from ...core.database import Base



class WorkCenter(Base):
    """ORM-модель рабочего центра"""

    __tablename__ = "work_centers"

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        nullable=False,
        index=True,
    )
    identifier: Mapped[str] = mapped_column(
        String(100),        # например, RC-001
        unique = True,
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(
        String(100),        # например, «Цех №1»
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

