from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.models.base import CamelModel

DiagramType = Literal["class", "flowchart", "sequence"]


class Diagram(CamelModel):
    id: str
    title: str
    type: DiagramType
    mermaid: str
    notes: list[str] = []


class UmlResponse(CamelModel):
    project_id: str
    feature_id: str
    feature_name: str
    fingerprint: str
    overview: str = ""
    key_flows: list[str] = []
    diagrams: list[Diagram] = []
    source: Literal["llm", "heuristic"] = "heuristic"  # source of the overview; diagrams are always static
    model: str | None = None
    cached: bool = False
    warnings: list[str] = []
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TerminateResponse(CamelModel):
    project_id: str
    status: str = "terminated"