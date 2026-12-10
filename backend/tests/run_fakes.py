from datetime import datetime

from app.agents.base import BaseAgent
from app.agents.context import AgentContext
from app.agents.contract import AgentResult
from app.models.run import RunRecord
from app.services.testing.manager import RunManager


async def direct_runner(cls: type[BaseAgent], ctx: AgentContext) -> AgentResult:
    return await cls().safe_run(ctx)  # no shared semaphore, so tests can use separate event loops


class FakeRunRepo:
    def __init__(self) -> None:
        self.runs: dict[str, RunRecord] = {}

    async def save(self, run: RunRecord, expires_at: datetime) -> None:
        self.runs[run.run_id] = run.model_copy(deep=True)

    async def get(self, project_id: str, run_id: str) -> RunRecord | None:
        run = self.runs.get(run_id)
        return run if run and run.project_id == project_id else None

    async def latest(self, project_id: str) -> RunRecord | None:
        mine = [r for r in self.runs.values() if r.project_id == project_id]
        return max(mine, key=lambda r: r.created_at, default=None)


class InlineManager(RunManager):
    """Runs the whole job inside the request, so TestClient (one event loop per request) can test it."""

    async def start(self, run, ctx, requested, master, repo, expires_at):
        self._active[run.project_id] = run.run_id
        self._live[run.run_id] = run
        await self._go(run, ctx, requested, master, repo, expires_at)