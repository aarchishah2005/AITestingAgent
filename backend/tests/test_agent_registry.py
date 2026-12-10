import pytest

from app.agents.base import BaseAgent
from app.agents.contract import AgentResult
from app.agents.registry import AgentRegistry, build_default_registry
from tests.agent_fakes import make_ctx, make_llm
from tests.fixture_app import FULLSTACK_APP


class ReactOnly(BaseAgent):
    name = "react_only"
    requires_frameworks = ("react",)

    async def run(self, ctx):
        return AgentResult.from_issues(self.name, [])


class Boom(BaseAgent):
    name = "boom"

    async def run(self, ctx):
        raise RuntimeError("kaput")


def test_default_registry_and_lookup_errors():
    reg = build_default_registry()
    assert reg.names() == ["static", "unit_test"]
    with pytest.raises(KeyError):
        reg.get("nope")


def test_duplicate_registration_rejected():
    reg = AgentRegistry()
    reg.register(ReactOnly)
    with pytest.raises(ValueError):
        reg.register(ReactOnly)


def test_applicability_rules(tmp_path, write_tree):
    ctx = make_ctx(tmp_path, FULLSTACK_APP, write_tree)
    reg = build_default_registry()
    reg.register(ReactOnly)
    assert reg.check("static", ctx) is None
    assert reg.check("react_only", ctx) is None  # the fixture has React
    assert "Gemini" in reg.check("unit_test", ctx)  # no LLM

    llm, _ = make_llm(lambda p: "{}")
    ctx_llm = make_ctx(tmp_path / "again", FULLSTACK_APP, write_tree, llm=llm)
    assert reg.check("unit_test", ctx_llm) is None
    assert [c.name for c in reg.applicable(ctx_llm)] == ["react_only", "static", "unit_test"]

    no_react = ctx_llm.stack_profile.model_copy(update={"frameworks": ["express"]})
    ctx_llm.stack_profile = no_react
    assert reg.check("react_only", ctx_llm) == "Requires one of: react."


def test_static_needs_a_package_json(tmp_path, write_tree):
    ctx = make_ctx(tmp_path, {"notes.txt": "x"}, write_tree)
    assert "package.json" in build_default_registry().check("static", ctx)


def test_safe_run_converts_exceptions_to_error_results(tmp_path, write_tree):
    import asyncio

    ctx = make_ctx(tmp_path, FULLSTACK_APP, write_tree)
    res = asyncio.run(Boom().safe_run(ctx))
    assert res.status == "error" and "kaput" in res.metrics["error"]