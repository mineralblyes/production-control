import uvicorn
from fastapi import FastAPI





app = FastAPI()


# ========== ROOT ENDPOINT ==========

@app.get("/")
async def root():
    return {
        "message": "This is production-control",
    }

# ================ RUN ===============

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
    )
