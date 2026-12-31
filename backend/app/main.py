import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import settings
from app.db import engine, init_db
from app.agent.daily import scheduler_loop
from app.routers import agent, applications, auth, jobs, profile
from app.services import nexus


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    task = asyncio.create_task(scheduler_loop()) if settings.daily_run_enabled else None
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Job Hunt Agent", version="0.8.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(jobs.router)
app.include_router(agent.router)
app.include_router(applications.router)


@app.get("/api/health")
def health() -> dict:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "db": "ok",
        "ai_enabled": nexus.enabled() or bool(settings.anthropic_api_key),
        "ai_route": "nexus" if nexus.enabled() else "claude" if settings.anthropic_api_key else None,
        "agent_ai": bool(settings.anthropic_api_key),
        "model": settings.anthropic_model if settings.anthropic_api_key else None,
        "job_source": "adzuna" if settings.adzuna_app_id and settings.adzuna_app_key else "sample",
    }
