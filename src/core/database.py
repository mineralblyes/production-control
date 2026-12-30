
import logging

from collections.abc import AsyncGenerator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase

from ..core.config import settings
from .exceptions import DatabaseUnavailable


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


@event.listens_for(engine.sync_engine, "do_connect")
def connect_database(
    dialect,
    connection_record,
    args,
    kwargs,
):
    """Перехватить OSError только при открытии нового соединения с PostgreSQL."""
    try:
        return dialect.connect(*args, **kwargs)
    except OSError as exc:
        raise DatabaseUnavailable("Нет подключения к БД") from exc


# --------------- Создать сессию --------------
async_session_maker = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)



async def check_db_connection() -> bool:
    """Проверить доступность PostgreSQL запросом SELECT 1 и вернуть True или False."""
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    except (OSError, SQLAlchemyError):
        logger.error("PostgreSQL недоступна: операции с БД не работают")
        return False
    return True



async def init_db() -> None:
    """Проверить БД при старте API и продолжить запуск даже при недоступной БД."""
    await check_db_connection()



async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Выдать сессию на время запроса и при любой ошибке откатить транзакцию."""

    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()



async def dispose_engine() -> None:
    """Закрыть свободные соединения в пуле при остановке API или завершении задачи Celery."""
    await engine.dispose()
