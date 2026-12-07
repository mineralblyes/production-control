
import logging

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase

from ..core.config import settings


logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """ Базовая ORM-модель данных """
    pass


# ------------ Движок PostgreSQL ------------
engine = create_async_engine(
    settings.DATABASE_URL,
    pool_size=settings.database_pool_size,
    echo=settings.debug,
    hide_parameters=True,
)
# --------------- Создать сессию --------------
async_session_maker = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)



async def check_db_connection() -> bool:
    """Проверить подключение PostgreSQL"""
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    except (OSError, SQLAlchemyError):
        logger.error("PostgreSQL недоступна: операции с БД не работают")
        return False
    return True



async def init_db() -> None:
    """Проверить и подключить PostgreSQL"""
    await check_db_connection()



async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield-ит сессию БД. Зависимость для FastAPI"""

    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()



async def dispose_engine() -> None:
    """Закрыть движок PostgreSQL"""
    await engine.dispose()
