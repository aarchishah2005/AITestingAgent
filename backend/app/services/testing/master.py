"""Master Agent: analyze -> plan -> dispatch agents in parallel -> aggregate."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.agents.base import BaseAgent
from app.agents.context import AgentContext
from app.agents.contract import AgentResult
from app.agents.registry import AgentRegistry
from app.agents.runner import run_agent
from app.models.run import AgentProgress, RunRecord, now, snapshot
from app.services.testing.aggregator import aggregate
from app.services.testing.planner import plan_agents

Notify = Callable[[RunRecord, dict[str, Any]], Awaitable[None]]
Runner = Callable[[type[BaseAgent], AgentContext], Awaitable[AgentResult]]


class MasterAgent:
    def __init__(self, registry: AgentRegistry, runner: Runner = run_agent) -> None:
        self.registry = registry
        self.runner = runner

    async def execute(self, run: RunRecord, ctx: AgentContext, requested: list[str] | None, notify: Notify) -> RunRecord:
        run.status = "running"
        run.plan = plan_agents(ctx, self.registry, requested)
        run.agents = [
            AgentProgress(name=p.agent, state="pending" if p.run else "skipped", reason=None if p.run else p.reason)
            for p in run.plan
        ]
        await notify(run, {"type": "status", "status": run.status, "agents": [snapshot(a) for a in run.agents]})
        by_name = {a.name: a for a in run.agents}

        async def one(agent_name: str) -> None:
            prog = by_name[agent_name]
            prog.state, prog.started_at = "running", now()
            await notify(run, {"type": "agent", "agent": snapshot(prog)})
            try:
                result = await self.runner(self.registry.get(agent_name), ctx)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # the runner already wraps agents; this is a last resort
                result = AgentResult.error(agent_name, f"{type(exc).__name__}: {exc}")
            run.results.append(result)
            prog.state = result.status
            prog.issue_count = len(result.issues)
            prog.reason = str(result.metrics.get("error", ""))[:300] or None if result.status == "error" else None
            prog.finished_at = now()
            await notify(run, {"type": "agent", "agent": snapshot(prog)})

        await asyncio.gather(*(one(p.agent) for p in run.plan if p.run))
        run.report = aggregate(run.results, run.agents)
        run.status, run.finished_at = "completed", now()
        await notify(run, {"type": "done", "run": snapshot(run)})
        return run