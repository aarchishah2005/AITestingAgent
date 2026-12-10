import asyncio

from app.agents.base import BaseAgent
from app.agents.context import AgentContext
from app.agents.contract import AgentResult

_sem: asyncio.Semaphore | None = None
_sem_size = 0


def _semaphore(size: int) -> asyncio.Semaphore:
    global _sem, _sem_size
    if _sem is None or _sem_size != size:
        _sem, _sem_size = asyncio.Semaphore(max(1, size)), size
    return _sem


async def run_agent(agent_cls: type[BaseAgent], ctx: AgentContext) -> AgentResult:
    """Concurrency-limited, time-limited agent execution."""
    async with _semaphore(ctx.settings.agent_max_concurrency):
        try:
            return await asyncio.wait_for(agent_cls().safe_run(ctx), ctx.settings.agent_run_timeout_seconds)
        except asyncio.TimeoutError:
            return AgentResult.error(agent_cls.name, "Agent timed out.")