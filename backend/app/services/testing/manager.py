"""Runs the Master Agent as a background task, persists progress, and publishes events."""

import asyncio
import logging
from datetime import datetime
from typing import Any

from app.agents.context import AgentContext
from app.models.run import RunRecord, now, snapshot
from app.services.testing.events import EventBus
from app.services.testing.master import MasterAgent

logger = logging.getLogger(__name__)


class RunManager:
    def __init__(self) -> None:
        self.bus = EventBus()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._active: dict[str, str] = {}  # project_id -> run_id
        self._live: dict[str, RunRecord] = {}

    def active_run(self, project_id: str) -> str | None:
        return self._active.get(project_id)

    def live(self, run_id: str) -> RunRecord | None:
        return self._live.get(run_id)

    async def start(
        self, run: RunRecord, ctx: AgentContext, requested: list[str] | None, master: MasterAgent,
        repo: Any, expires_at: datetime,
    ) -> None:
        self._active[run.project_id] = run.run_id
        self._live[run.run_id] = run
        await self._save(repo, run, expires_at)
        task = asyncio.create_task(self._go(run, ctx, requested, master, repo, expires_at))
        self._tasks[run.run_id] = task
        task.add_done_callback(lambda _t, rid=run.run_id: self._tasks.pop(rid, None))

    async def _save(self, repo: Any, run: RunRecord, expires_at: datetime) -> None:
        try:
            await repo.save(run, expires_at)
        except Exception:
            logger.warning("could not persist test run %s", run.run_id, exc_info=True)

    async def _go(
        self, run: RunRecord, ctx: AgentContext, requested: list[str] | None, master: MasterAgent,
        repo: Any, expires_at: datetime,
    ) -> None:
        async def notify(r: RunRecord, event: dict[str, Any]) -> None:
            await self._save(repo, r, expires_at)
            self.bus.publish(r.run_id, event)

        try:
            await master.execute(run, ctx, requested, notify)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("test run %s failed", run.run_id)
            run.status, run.error, run.finished_at = "failed", f"{type(exc).__name__}: {exc}", now()
            await self._save(repo, run, expires_at)
            self.bus.publish(run.run_id, {"type": "done", "run": snapshot(run)})
        finally:
            if self._active.get(run.project_id) == run.run_id:
                del self._active[run.project_id]
            self._live.pop(run.run_id, None)
            self.bus.close(run.run_id)