from datetime import datetime
from typing import Any

from app.services.llm.backend import RawResponse


class ApiError(Exception):
    def __init__(self, code: int, message: str = "api error") -> None:
        super().__init__(message)
        self.code = code


class FakeBackend:
    """Scripted backend: each item is a JSON/text string or an Exception. The last item repeats."""

    model = "fake-model"

    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[str] = []

    async def complete(self, *, prompt: str, system: str | None, schema: Any, temperature: float,
                       timeout_s: float, max_output_tokens: int) -> RawResponse:
        self.calls.append(prompt)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return RawResponse(text=item, input_tokens=10, output_tokens=5, total_tokens=15)


class InMemoryLLMCache:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    async def get(self, key: str) -> dict[str, Any] | None:
        return self.docs.get(key)

    async def put(self, key: str, doc: dict[str, Any]) -> None:
        self.docs[key] = doc


class InMemoryFeatureRepo:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    async def save(self, project_id: str, response: dict[str, Any], expires_at: datetime) -> None:
        self.docs[project_id] = {"_id": project_id, "fingerprint": response["fingerprint"], "response": response}

    async def get(self, project_id: str) -> dict[str, Any] | None:
        return self.docs.get(project_id)