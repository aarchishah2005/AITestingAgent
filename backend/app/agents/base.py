import asyncio
import logging
from abc import ABC, abstractmethod
from typing import ClassVar

from app.agents.context import AgentContext
from app.agents.contract import AgentResult

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Every testing/analysis agent returns the shared AgentResult contract."""

    name: ClassVar[str] = "base"
    description: ClassVar[str] = ""
    requires_frameworks: ClassVar[tuple[str, ...]] = ()  # any-of; empty = no requirement
    needs_llm: ClassVar[bool] = False

    @classmethod
    def applicability(cls, ctx: AgentContext) -> str | None:
        """None if the agent applies to this project, else a human-readable skip reason."""
        if cls.needs_llm and (ctx.llm is None or not ctx.llm.configured):
            return "Gemini is not configured (set GEMINI_API_KEY)."
        if cls.requires_frameworks and not set(cls.requires_frameworks) & set(ctx.stack_profile.frameworks):
            return f"Requires one of: {', '.join(cls.requires_frameworks)}."
        return None

    @abstractmethod
    async def run(self, ctx: AgentContext) -> AgentResult:
        raise NotImplementedError

    async def safe_run(self, ctx: AgentContext) -> AgentResult:
        try:
            return await self.run(ctx)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # an agent must never crash the caller
            logger.exception("agent %s failed", self.name)
            return AgentResult.error(self.name, f"{type(exc).__name__}: {exc}")