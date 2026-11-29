from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from .api.v1.routers import health



@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifecycle manager для FastAPI

    Выполняется при:
    - startup: настройка логирования
    - shutdown: закрытие подключений к БД
    """

    print("🟢 App star 🟢") # Startup
    yield
    print("🔴 App stop 🔴") # Shutdown



app = FastAPI(
    description="REST API для управления библиотечным каталогом",
    lifespan=lifespan,
)


# ============================================== ROOT ENDPOINT ===========================================

@app.get("/")
async def root():
    return {
        "message": "This is production-control",
    }

# ================================================ ROUTERS ================================================

# API v1
app.include_router(
    health.router,
)



# ================================================= RUN ==================================================

if __name__ == "__main__":

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
    )
