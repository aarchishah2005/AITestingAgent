"""generate_text / generate_structured with retries, backoff, timeout, token logging and Mongo caching."""

import asyncio
# from curses import meta
import hashlib
import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel

from app.core.config import Settings
from app.services.llm.backend import (
    LLMBackend,
    LLMConfigError,
    LLMEmptyResponse,
    LLMError,
    LLMOutputError,
    RawResponse,
)

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504})
_RETRYABLE_NAMES = frozenset({"ReadTimeout", "ConnectTimeout", "ConnectError", "RemoteProtocolError", "ServerError"})
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


class LLMCache(Protocol):
    async def get(self, key: str) -> dict[str, Any] | None: ...
    async def put(self, key: str, doc: dict[str, Any]) -> None: ...


@dataclass
class LLMResponse:
    text: str
    model: str
    cached: bool
    attempts: int
    prompt_id: str
    latency_s: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


@dataclass
class StructuredResponse(Generic[T]):
    data: T
    meta: LLMResponse


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, ConnectionError, LLMEmptyResponse)):
        return True
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code in RETRYABLE_STATUS
    return type(exc).__name__ in _RETRYABLE_NAMES


def make_cache_key(
    *,
    model: str,
    prompt_id: str,
    system: str | None,
    prompt: str,
    schema: type[BaseModel] | None,
    temperature: float,
    file_hashes: Sequence[str],
) -> str:
    payload = {
        "v": 1,
        "model": model,
        "prompt_id": prompt_id,
        "system": system or "",
        "prompt": prompt,
        "schema": schema.model_json_schema() if schema is not None else None,
        "temperature": temperature,
        "files": sorted(set(file_hashes)),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _validate(schema: type[T], text: str) -> T:
    return schema.model_validate_json(_FENCE_RE.sub("", text.strip()))


class LLMService:
    def __init__(
        self,
        backend: LLMBackend | None,
        cache: LLMCache,
        settings: Settings,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.backend = backend
        self.cache = cache
        self.settings = settings
        self._sleep = sleep

    @property
    def configured(self) -> bool:
        return self.backend is not None

    # ------------------------------------------------------------------ public
    async def generate_text(
        self,
        prompt: str,
        *,
        system: str | None = None,
        prompt_id: str = "adhoc",
        file_hashes: Sequence[str] = (),
        temperature: float | None = None,
        use_cache: bool = True,
    ) -> LLMResponse:
        meta, _ = await self._run(prompt, None, system, prompt_id, file_hashes, temperature, use_cache)
        return meta

    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        system: str | None = None,
        prompt_id: str = "adhoc",
        file_hashes: Sequence[str] = (),
        temperature: float | None = None,
        use_cache: bool = True,
    ) -> StructuredResponse[T]:
        meta, data = await self._run(prompt, schema, system, prompt_id, file_hashes, temperature, use_cache)
        assert data is not None
        return StructuredResponse(data=data, meta=meta)  # type: ignore[arg-type]

    # ---------------------------------------------------------------- internals
    async def _run(
        self,
        prompt: str,
        schema: type[BaseModel] | None,
        system: str | None,
        prompt_id: str,
        file_hashes: Sequence[str],
        temperature: float | None,
        use_cache: bool,
    ) -> tuple[LLMResponse, BaseModel | None]:
        s = self.settings
        temp = s.llm_temperature if temperature is None else temperature
        model = (
            self.backend.model
            if self.backend is not None
            else getattr(s, "gemini_model", "gemini")
        )
        started = time.monotonic()
        cache_on = use_cache and s.llm_cache_enabled
        key = make_cache_key(
            model=model, prompt_id=prompt_id, system=system, prompt=prompt,
            schema=schema, temperature=temp, file_hashes=file_hashes,
        )
        # Model-independent key used only for offline cache recovery.
        offline_key = make_cache_key(
            model="__offline_fallback__",
            prompt_id=prompt_id,
            system=system,
            prompt=prompt,
            schema=schema,
            temperature=temp,
            file_hashes=file_hashes,
        )

        if cache_on:
            hit = None

            if self.backend is None:
                # Offline mode: first try the model-independent cache key.
                hit = await self._cache_get(offline_key)

                # Fallback for responses cached before offline aliases existed.
                if hit is None:
                    hit = await self._cache_get(key)
            else:
                # Online mode: use the model-specific cache key.
                hit = await self._cache_get(key)

            if hit is not None:
                try:
                    data = _validate(schema, hit["text"]) if schema is not None else None
                except ValueError:
                    hit = None

                if hit is not None:
                    meta = LLMResponse(
                        text=hit["text"],
                        model=hit.get("model", model),
                        cached=True,
                        attempts=0,
                        prompt_id=prompt_id,
                        latency_s=time.monotonic() - started,
                        input_tokens=hit.get("input_tokens"),
                        output_tokens=hit.get("output_tokens"),
                        total_tokens=hit.get("total_tokens"),
                    )
                    self._log(meta)
                    return meta, data

        if self.backend is None:
            raise LLMConfigError("GEMINI_API_KEY is not set and no cached response exists.")

        raw, attempts = await self._complete_with_retry(prompt, system, schema, temp)
        data: BaseModel | None = None
        if schema is not None:
            try:
                data = _validate(schema, raw.text)
            except ValueError as exc:
                logger.warning("llm invalid structured output prompt_id=%s: %s", prompt_id, str(exc)[:200])
                repair = (
                    f"{prompt}\n\nYour previous reply was not valid ({str(exc)[:300]}). "
                    "Reply again with ONLY valid JSON that matches the schema."
                )
                raw, extra = await self._complete_with_retry(repair, system, schema, temp)
                attempts += extra
                try:
                    data = _validate(schema, raw.text)
                except ValueError as exc2:
                    raise LLMOutputError(f"Model returned invalid JSON twice: {str(exc2)[:200]}") from exc2

        meta = LLMResponse(
            text=raw.text, model=model, cached=False, attempts=attempts, prompt_id=prompt_id,
            latency_s=time.monotonic() - started, input_tokens=raw.input_tokens,
            output_tokens=raw.output_tokens, total_tokens=raw.total_tokens,
        )
        self._log(meta)
        if cache_on:
            await self._cache_put(key, meta)
            await self._cache_put(offline_key, meta)
        return meta, data

    async def _complete_with_retry(
        self, prompt: str, system: str | None, schema: type[BaseModel] | None, temperature: float
    ) -> tuple[RawResponse, int]:
        s = self.settings
        assert self.backend is not None
        last: Exception | None = None
        attempt = 0
        for attempt in range(1, s.llm_max_retries + 2):
            try:
                raw = await self.backend.complete(
                    prompt=prompt, system=system, schema=schema, temperature=temperature,
                    timeout_s=s.llm_timeout_seconds, max_output_tokens=s.llm_max_output_tokens,
                )
                return raw, attempt
            except LLMConfigError:
                raise
            except Exception as exc:  # provider errors vary by SDK version
                last = exc
                if not is_retryable(exc) or attempt > s.llm_max_retries:
                    break
                delay = min(s.llm_backoff_max_seconds, s.llm_backoff_base_seconds * 2 ** (attempt - 1))
                delay *= random.uniform(0.5, 1.0)
                logger.warning("llm retry attempt=%d delay=%.2fs error=%s", attempt, delay, str(exc)[:200])
                await self._sleep(delay)
        raise LLMError(f"LLM call failed after {attempt} attempt(s): {last}") from last

    async def _cache_get(self, key: str) -> dict[str, Any] | None:
        try:
            doc = await self.cache.get(key)
        except Exception:
            logger.warning("llm cache read failed", exc_info=True)
            return None
        return doc if doc and isinstance(doc.get("text"), str) else None

    async def _cache_put(self, key: str, meta: LLMResponse) -> None:
        try:
            await self.cache.put(
                key,
                {
                    "text": meta.text, "model": meta.model, "prompt_id": meta.prompt_id,
                    "input_tokens": meta.input_tokens, "output_tokens": meta.output_tokens,
                    "total_tokens": meta.total_tokens,
                },
            )
        except Exception:
            logger.warning("llm cache write failed", exc_info=True)

    @staticmethod
    def _log(meta: LLMResponse) -> None:
        logger.info(
            "llm_call prompt_id=%s model=%s cached=%s attempts=%d in=%s out=%s total=%s latency=%.2fs",
            meta.prompt_id, meta.model, meta.cached, meta.attempts,
            meta.input_tokens, meta.output_tokens, meta.total_tokens, meta.latency_s,
        )