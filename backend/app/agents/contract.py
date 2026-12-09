from typing import Any, Literal

from pydantic import Field

from app.models.base import CamelModel

Severity = Literal["low", "medium", "high", "critical"]
AgentStatus = Literal["passed", "failed", "error"]


class AgentIssue(CamelModel):
    severity: Severity
    file: str
    line: int
    title: str
    evidence: str
    suggested_fix: str  # serialized as "suggestedFix"


class AgentResult(CamelModel):
    agent: str
    status: AgentStatus
    issues: list[AgentIssue] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_issues(
        cls, agent: str, issues: list[AgentIssue], metrics: dict[str, Any] | None = None
    ) -> "AgentResult":
        return cls(
            agent=agent,
            status="failed" if issues else "passed",
            issues=issues,
            metrics=metrics or {},
        )

    @classmethod
    def error(cls, agent: str, message: str) -> "AgentResult":
        return cls(agent=agent, status="error", issues=[], metrics={"error": message})