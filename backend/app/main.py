from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.api.analytics_and_payroll import router as analytics_payroll_router
from app.api.auth import router as auth_router
from app.api.inbox import router as inbox_router
from app.api.inventory_and_ghtk import router as inventory_ghtk_router
from app.api.v3_scale import router as v3_scale_router
from app.config import settings
from app.db.database import AsyncSessionLocal, init_db
from app.etl.import_sheets import run_full_seed
from app.services.realtime import realtime_hub


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with AsyncSessionLocal() as session:
        seed_info = await run_full_seed(session)
        app.state.seed_info = seed_info
    yield


app = FastAPI(
    title=settings.app_name,
    version="3.0.0-scale",
    description="Fashion AI-Ops v3 Omnichannel & Production Scale: Multi-FB/Zalo/Shopee/TikTok, Safety Stock Sync, Alembic + Redis Worker + DLQ, Telegram Alerts & OpenAI Budget Guardrail, Staff CRUD & Audit Log",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(inbox_router)
app.include_router(inventory_ghtk_router)
app.include_router(analytics_payroll_router)
app.include_router(v3_scale_router)


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "version": "3.0.0-scale",
        "app": settings.app_name,
        "demo_mode": settings.demo_mode,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.openai_model if settings.llm_provider == "openai" else settings.gemini_model,
        "seed_info": getattr(app.state, "seed_info", None),
    }


@app.websocket("/ws/live")
async def websocket_live(ws: WebSocket):
    await realtime_hub.connect(ws)
    try:
        while True:
            _ = await ws.receive_text()
    except WebSocketDisconnect:
        await realtime_hub.disconnect(ws)
