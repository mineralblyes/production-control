
from html import escape
from pathlib import Path
from string import Template

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from .api.v1.routers import health, batches, products, tasks, webhooks, analytics
from .core.config import settings
from .core.database import dispose_engine, init_db
from .core.exceptions import register_exception_handlers


FRONTEND_INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"





@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifecycle manager для FastAPI

    Выполняется при:
    - startup: подключение к БД
    - shutdown: закрытие подключений к БД
    """

    try:
        # await init_db()         # Разкомментить когда есть PostgreSQL
        print("🟢 App start 🟢") # Startup
        yield
    finally:
        await dispose_engine()
        print("🔴 App stop 🔴") # Shutdown



app = FastAPI(
    title = settings.app_title,
    description = settings.app_description,
    version = settings.app_version,
    docs_url=settings.docs_url,
    redoc_url=settings.redoc_url,
    lifespan = lifespan,
)
register_exception_handlers(app)



# ============================================== ROOT ENDPOINT ===========================================

@app.get("/", response_class=HTMLResponse)
async def root():
    return Template(FRONTEND_INDEX.read_text(encoding="utf-8")).substitute(
        app_title=escape(settings.app_title),
        app_description=escape(settings.app_description),
        app_version=escape(settings.app_version),
        docs_path=escape(settings.docs_url, quote=True),
    )


# @app.get("/")
# async def root(request: Request):
#     """Корневой эндпоинт"""
#     return {
#         "Message": "Hi!",
#         "App": settings.app_title,
#         "Description": settings.app_description,
#         "Version": settings.app_version,
#         "Docs": str(request.url_for("swagger_ui_html")),
#         }



# ================================================ ROUTERS ================================================


# API v1
app.include_router(
    health.router,
    prefix=settings.api_v1_prefix,
)
app.include_router(
    batches.router,
    prefix=settings.api_v1_prefix,
)
# app.include_router(
#     products.router,
#     prefix=settings.api_v1_prefix,
# )
# app.include_router(
#     tasks.router,
#     prefix=settings.api_v1_prefix,
# )
# app.include_router(
#     webhooks.router,
#     prefix=settings.api_v1_prefix,
# )
# app.include_router(
#     analytics.router,
#     prefix=settings.api_v1_prefix,
# )


# ================================================= RUN ==================================================


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
    )
