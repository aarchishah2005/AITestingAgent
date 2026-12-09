from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.models.base import CamelModel

Source = Literal["llm", "heuristic"]


class FeatureRoute(CamelModel):
    method: str
    path: str
    file: str
    line: int
    handler: str | None = None


class Feature(CamelModel):
    id: str
    name: str
    description: str
    files: list[str] = []
    routes: list[FeatureRoute] = []
    models: list[str] = []
    components: list[str] = []
    hooks: list[str] = []
    file_count: int = 0
    source: Source = "heuristic"
    cluster_ids: list[str] = []


class SharedCode(CamelModel):
    files: list[str] = []
    routes: list[FeatureRoute] = []
    note: str = ""


class FeaturesResponse(CamelModel):
    project_id: str
    fingerprint: str
    features: list[Feature] = []
    shared: SharedCode = Field(default_factory=SharedCode)
    source: Source = "heuristic"
    model: str | None = None
    cached: bool = False
    warnings: list[str] = []
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))