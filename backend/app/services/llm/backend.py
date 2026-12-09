"""Provider layer. LLMService only depends on the LLMBackend protocol, so tests use a fake."""

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel


class LLMError(Exception):
    pass


class LLMConfigError(LLMError):
    pass


class LLMOutputError(LLMError):
    pass


class LLMEmptyResponse(LLMError):
    """Retryable: the model returned no text (blocked, truncated or transient)."""


@dataclass
class RawResponse:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    finish_reason: str | None = None


class LLMBackend(Protocol):
    model: str

    async def complete(
        self,
        *,
        prompt: str,
        system: str | None,
        schema: type[BaseModel] | None,
        temperature: float,
        timeout_s: float,
        max_output_tokens: int,
    ) -> RawResponse: ...


class GeminiBackend:
    def __init__(self, api_key: str, model: str, thinking_budget: int | None = None) -> None:
        if not api_key:
            raise LLMConfigError("GEMINI_API_KEY is not set.")
        from google import genai

        self.model = model
        self._thinking_budget = thinking_budget
        self._client = genai.Client(api_key=api_key)

    async def complete(
        self,
        *,
        prompt: str,
        system: str | None,
        schema: type[BaseModel] | None,
        temperature: float,
        timeout_s: float,
        max_output_tokens: int,
    ) -> RawResponse:
        from google.genai import types

        config: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
            "http_options": types.HttpOptions(timeout=int(timeout_s * 1000)),
        }
        if system:
            config["system_instruction"] = system
        if schema is not None:  # JSON mode
            config["response_mime_type"] = "application/json"
            config["response_schema"] = schema
        if self._thinking_budget is not None:
            config["thinking_config"] = types.ThinkingConfig(thinking_budget=self._thinking_budget)

        response = await asyncio.wait_for(
            self._client.aio.models.generate_content(
                model=self.model, contents=prompt, config=types.GenerateContentConfig(**config)
            ),
            timeout=timeout_s + 5,
        )
        text = response.text or ""
        finish = None
        if response.candidates:
            finish = str(getattr(response.candidates[0], "finish_reason", None))
        if not text.strip():
            raise LLMEmptyResponse(f"Empty model response (finish_reason={finish}).")
        usage = response.usage_metadata
        return RawResponse(
            text=text,
            input_tokens=getattr(usage, "prompt_token_count", None),
            output_tokens=getattr(usage, "candidates_token_count", None),
            total_tokens=getattr(usage, "total_token_count", None),
            finish_reason=finish,
        )