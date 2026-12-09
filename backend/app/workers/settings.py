"""ARQ worker. Run: arq app.workers.settings.WorkerSettings"""

from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.db import mongo
from app.services.cleanup import run_cleanup_once
from app.services.repository import ProjectRepository

_settings = get_settings()


async def startup(ctx: dict[str, Any]) -> None:
    mongo.connect(_settings)
    ctx["repo"] = ProjectRepository(mongo.db)


async def shutdown(ctx: dict[str, Any]) -> None:
    mongo.close()


async def cleanup_workspaces(ctx: dict[str, Any]) -> dict[str, list[str]]:
    return await run_cleanup_once(ctx["repo"], _settings)


class WorkerSettings:
    functions = [cleanup_workspaces]
    cron_jobs = [cron(cleanup_workspaces, minute=set(range(0, 60, 5)))]
    redis_settings = RedisSettings.from_dsn(_settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown