"""Master Agent planning: rule-based (facts from the StackProfile), so it costs no LLM tokens."""

from app.agents.context import AgentContext
from app.agents.registry import AgentRegistry
from app.models.run import PlanItem


def plan_agents(ctx: AgentContext, registry: AgentRegistry, requested: list[str] | None = None) -> list[PlanItem]:
    names = [n for n in registry.names() if requested is None or n in requested]
    scope = (
        f"Scoped to {len(ctx.scope_files)} file(s)."
        if ctx.scope_files is not None
        else "Whole project."
    )
    items: list[PlanItem] = []
    for name in names:
        cls = registry.get(name)
        reason = cls.applicability(ctx)
        if reason is not None:
            items.append(PlanItem(agent=name, run=False, reason=reason))
        else:
            items.append(PlanItem(agent=name, run=True, reason=f"{cls.description} {scope}".strip()))
    return items