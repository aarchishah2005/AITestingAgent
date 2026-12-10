from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field

from app.agents.contract import AgentResult, Severity
from app.models.base import CamelModel

RunStatus = Literal["queued", "running", "completed", "failed"]
AgentState = Literal["pending", "running", "passed", "failed", "error", "skipped"]
Verdict = Literal["pass", "fail", "error"]


def now() -> datetime:
    return datetime.now(UTC)


class PlanItem(CamelModel):
    agent: str
    run: bool
    reason: str


class AgentProgress(CamelModel):
    name: str
    state: AgentState = "pending"
    reason: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    issue_count: int = 0


class BugFix(CamelModel):
    id: str
    severity: Severity
    file: str
    line: int
    title: str
    evidence: str
    suggested_fix: str
    agents: list[str]
    occurrences: int = 1


class ReportSummary(CamelModel):
    verdict: Verdict
    headline: str
    total_issues: int
    by_severity: dict[str, int]
    by_agent: dict[str, int]
    agents_run: int
    agents_skipped: int
    agents_errored: int


class Report(CamelModel):
    summary: ReportSummary
    items: list[BugFix] = []
    notes: list[str] = []


class RunRecord(CamelModel):
    run_id: str
    project_id: str
    feature_id: str | None = None
    feature_name: str | None = None
    scope_file_count: int | None = None
    status: RunStatus = "queued"
    plan: list[PlanItem] = []
    agents: list[AgentProgress] = []
    results: list[AgentResult] = []
    report: Report | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=now)
    finished_at: datetime | None = None


def snapshot(model: CamelModel) -> dict[str, Any]:
    """JSON-safe camelCase dict for WebSocket events."""
    return model.model_dump(mode="json", by_alias=True)