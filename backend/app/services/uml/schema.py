from pydantic import BaseModel, Field


class UmlSummaryOutput(BaseModel):
    overview: str = Field(description="At most 60 words, plain language")
    key_flows: list[str] = Field(description="2-4 short user-visible flows, max 12 words each")