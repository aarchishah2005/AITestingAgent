"""Gemini output schema. Plain BaseModel with no defaults (Gemini's schema subset rejects defaults)."""

from pydantic import BaseModel, Field


class LLMFeature(BaseModel):
    name: str = Field(description="Short Title Case feature name, 2-4 words")
    description: str = Field(description="One plain sentence, max 20 words")
    cluster_ids: list[str] = Field(description="Cluster ids that make up this feature")
    files: list[str] = Field(description="Only when splitting a cluster: exact file paths of this part; otherwise []")


class FeatureDetectionOutput(BaseModel):
    features: list[LLMFeature]
    shared_cluster_ids: list[str] = Field(description="Cluster ids that are shared/utility code")
    shared_note: str = Field(description="One short sentence about the shared code, or empty string")