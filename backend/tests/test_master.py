import asyncio

from app.agents.base import BaseAgent
from app.agents.contract import AgentIssue, AgentResult
from app.agents.registry import AgentRegistry
from app.models.run import RunRecord
from app.services.testing import EventBus, MasterAgent, plan_agents
from tests.agent_fakes import make_ctx
from tests.fixture_app import FULLSTACK_APP
from tests.run_fakes import direct_runner


class Finds(BaseAgent):
    name = "finds"
    description = "Finds a bug."

    async def run(self, ctx):
        return AgentResult.from_issues(self.name, [AgentIssue(
            severity="high", file="a.js", line=3, title="Bad thing", evidence="e", suggested_fix="f")])


class Clean(BaseAgent):
    name = "clean"

    async def run(self, ctx):
        return AgentResult.from_issues(self.name, [])


class Crashes(BaseAgent):
    name = "crashes"

    async def run(self, ctx):
        raise RuntimeError("kaput")


class NeedsVue(BaseAgent):
    name = "needs_vue"
    requires_frameworks = ("vue",)

    async def run(self, ctx):
        return AgentResult.from_issues(self.name, [])


def registry():
    reg = AgentRegistry()
    for cls in (Finds, Clean, Crashes, NeedsVue):
        reg.register(cls)
    return reg


def test_plan_marks_inapplicable_agents(tmp_path, write_tree):
    ctx = make_ctx(tmp_path, FULLSTACK_APP, write_tree)
    plan = {p.agent: p for p in plan_agents(ctx, registry())}
    assert plan["finds"].run and "Whole project" in plan["finds"].reason
    assert not plan["needs_vue"].run and "vue" in plan["needs_vue"].reason
    only = plan_agents(ctx, registry(), ["clean"])
    assert [p.agent for p in only] == ["clean"]


def test_master_dispatches_all_and_aggregates(tmp_path, write_tree):
    ctx = make_ctx(tmp_path, FULLSTACK_APP, write_tree)
    events = []

    async def notify(run, event):
        events.append(event)

    run = RunRecord(run_id="r" * 32, project_id="p" * 32)
    asyncio.run(MasterAgent(registry(), runner=direct_runner).execute(run, ctx, None, notify))

    states = {a.name: a.state for a in run.agents}
    assert states == {"clean": "passed", "crashes": "error", "finds": "failed", "needs_vue": "skipped"}
    assert run.status == "completed" and run.finished_at is not None
    assert run.report.summary.verdict == "fail" and len(run.report.items) == 1
    assert any("crashes could not complete" in n for n in run.report.notes)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "status" and kinds[-1] == "done" and kinds.count("agent") == 6  # 3 agents x (running, final)
    assert events[-1]["run"]["report"]["summary"]["verdict"] == "fail"


def test_event_bus_fan_out_and_close():
    async def go():
        bus = EventBus()
        q1, q2 = bus.subscribe("r"), bus.subscribe("r")
        bus.publish("r", {"type": "x"})
        bus.close("r")
        assert await q1.get() == {"type": "x"} and await q1.get() is None
        assert await q2.get() == {"type": "x"}
        bus.unsubscribe("r", q1)
        bus.unsubscribe("r", q2)
        bus.publish("r", {"type": "ignored"})

    asyncio.run(go())