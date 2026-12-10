import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import codemap, features, flows, projects, uml, agents, testing
from app.core.config import get_settings
from app.core.db import ensure_indexes, mongo
from app.services.cleanup import cleanup_loop
from app.services.repository import ProjectRepository

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.workspaces_dir.mkdir(parents=True, exist_ok=True)
    mongo.connect(settings)
    await ensure_indexes(mongo.db)
    task: asyncio.Task[None] | None = None
    if settings.cleanup_in_api:
        task = asyncio.create_task(cleanup_loop(ProjectRepository(mongo.db), settings))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        mongo.close()


_settings = get_settings()
app = FastAPI(title=_settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(projects.router)
app.include_router(flows.router)
app.include_router(codemap.router)
app.include_router(features.router)
app.include_router(features.router)
app.include_router(uml.router)
app.include_router(agents.router)
app.include_router(testing.router)

@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}