import logging
from http import HTTPStatus

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


logger = logging.getLogger(__name__)


def _status_code_name(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).name.lower()
    except ValueError:
        return f"http_{status_code}"


class DatabaseUnavailable(ConnectionError):
    pass


class AppException(Exception):
    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: str | None = None,
        *,
        extra: dict[str, str | None] | None = None,
    ):
        self.message = message
        self.status_code = status_code
        self.code = code or _status_code_name(status_code)
        self.extra = extra or {}
        super().__init__(message)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DatabaseUnavailable)
    async def database_unavailable(request: Request, exc: DatabaseUnavailable):
        return JSONResponse(
            status_code=503,
            content={"detail": "Нет подключения к БД", "code": "database_unavailable"},
        )

    @app.exception_handler(AppException)
    async def app_error(request: Request, exc: AppException):
        return JSONResponse(
            status_code=exc.status_code,
            content={**exc.extra, "detail": exc.message, "code": exc.code},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        error = exc.errors()[0]
        field = ".".join(str(part) for part in error["loc"])
        return JSONResponse(
            status_code=422,
            content={"detail": f"{field}: {error['msg']}", "code": "validation_error"},
        )

    @app.exception_handler(404)
    @app.exception_handler(405)
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": _status_code_name(exc.status_code)},
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error("Необработанная ошибка API", exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse(
            status_code=500,
            content={"detail": "Внутренняя ошибка сервера", "code": "internal_server_error"},
        )
