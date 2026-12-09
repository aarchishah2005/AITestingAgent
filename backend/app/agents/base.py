from abc import ABC, abstractmethod
from pathlib import Path

from app.agents.contract import AgentResult
from app.models.stack import StackProfile


class BaseAgent(ABC):
    """Every testing/analysis agent implements this and returns the shared contract."""

    name: str = "base"

    @abstractmethod
    async def run(self, workspace: Path, stack: StackProfile) -> AgentResult:
        raise NotImplementedError