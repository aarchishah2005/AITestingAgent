from app.agents.base import BaseAgent
from app.agents.context import AgentContext


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, type[BaseAgent]] = {}

    def register(self, cls: type[BaseAgent]) -> type[BaseAgent]:
        if cls.name in self._agents:
            raise ValueError(f"Agent already registered: {cls.name}")
        self._agents[cls.name] = cls
        return cls

    def get(self, name: str) -> type[BaseAgent]:
        try:
            return self._agents[name]
        except KeyError:
            raise KeyError(f"Unknown agent: {name}") from None

    def names(self) -> list[str]:
        return sorted(self._agents)

    def check(self, name: str, ctx: AgentContext) -> str | None:
        return self.get(name).applicability(ctx)

    def applicable(self, ctx: AgentContext) -> list[type[BaseAgent]]:
        return [self._agents[n] for n in self.names() if self._agents[n].applicability(ctx) is None]


def build_default_registry() -> AgentRegistry:
    from app.agents.static import StaticAnalysisAgent
    from app.agents.unit_test import UnitTestAgent

    reg = AgentRegistry()
    reg.register(StaticAnalysisAgent)
    reg.register(UnitTestAgent)
    return reg


registry = build_default_registry()