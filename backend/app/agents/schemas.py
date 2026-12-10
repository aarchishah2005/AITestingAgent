"""Gemini output schemas (plain models without defaults)."""

from pydantic import BaseModel, Field


class GeneratedTestFile(BaseModel):
    file_path: str = Field(description="Suggested test file name (it will be normalized)")
    code: str = Field(description="Complete test file source code")
    covers: list[str] = Field(description="Names of the exported symbols covered")


class UnitTestGenOutput(BaseModel):
    tests: list[GeneratedTestFile]


class FailureVerdict(BaseModel):
    test_name: str = Field(description="Exact failing test name")
    verdict: str = Field(description="app_bug or bad_test")
    reason: str = Field(description="One short sentence")
    severity: str = Field(description="low, medium, high or critical (app_bug only)")
    line: int = Field(description="1-based line in the source file, 0 if unknown")
    suggested_fix: str = Field(description="Concrete code change for app_bug, else empty")


class FailureClassification(BaseModel):
    verdicts: list[FailureVerdict]
    fixed_test_code: str = Field(description="Complete corrected test file if any bad_test, else empty string")