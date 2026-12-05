from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from . import ws
from .routers import core, forecasts, allocation, analytics

app = FastAPI(title="GridPower API", version="0.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5174", "http://localhost:5173"], # Allow both Vite ports
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(core.router)
app.include_router(forecasts.router)
app.include_router(allocation.router)
app.include_router(analytics.router)
app.include_router(ws.router)

@app.get("/health")
async def health():
    return {"status": "ok", "service": "gridpower-api"}