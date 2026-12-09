import asyncio
import logging

import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.services.llm.backend import LLMConfigError, LLMError, LLMOutputError
from app.services.llm.service import LLMService, is_retryable, make_cache_key
from tests.fakes import ApiError, FakeBackend, InMemoryLLMCache

GOOD = '{"name": "x", "count": 2}'


class Out(BaseModel):
    name: str
    count: int


def make(backend, cache=None, **kw):
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    settings = Settings(_env_file=None, llm_backoff_base_seconds=1.0, **kw)
    cache = cache if cache is not None else InMemoryLLMCache()
    return LLMService(backend, cache, settings, sleep=fake_sleep), sleeps


def test_text_is_cached():
    backend = FakeBackend(["hello"])
    svc, _ = make(backend)
    first = asyncio.run(svc.generate_text("p", prompt_id="t@v1"))
    second = asyncio.run(svc.generate_text("p", prompt_id="t@v1"))
    assert (first.text, first.cached, second.cached) == ("hello", False, True)
    assert len(backend.calls) == 1


def test_structured_parses_and_file_hashes_change_key():
    backend = FakeBackend([GOOD])
    svc, _ = make(backend)
    res = asyncio.run(svc.generate_structured("p", Out, file_hashes=["a"]))
    assert res.data == Out(name="x", count=2)
    asyncio.run(svc.generate_structured("p", Out, file_hashes=["a"]))
    assert len(backend.calls) == 1
    asyncio.run(svc.generate_structured("p", Out, file_hashes=["a", "b"]))
    assert len(backend.calls) == 2


def test_cache_key_depends_on_inputs():
    base = dict(model="m", prompt_id="p", system=None, prompt="x", schema=Out, temperature=0.2, file_hashes=["h"])
    assert make_cache_key(**base) == make_cache_key(**{**base, "file_hashes": ["h", "h"]})
    assert make_cache_key(**base) != make_cache_key(**{**base, "model": "other"})
    assert make_cache_key(**base) != make_cache_key(**{**base, "schema": None})


def test_retries_transient_errors_with_exponential_backoff():
    backend = FakeBackend([ApiError(503), ApiError(429), GOOD])
    svc, sleeps = make(backend)
    res = asyncio.run(svc.generate_structured("p", Out))
    assert res.meta.attempts == 3 and len(backend.calls) == 3
    assert len(sleeps) == 2 and sleeps[1] >= sleeps[0]


def test_non_retryable_error_is_not_retried():
    backend = FakeBackend([ApiError(400)])
    svc, sleeps = make(backend)
    with pytest.raises(LLMError):
        asyncio.run(svc.generate_text("p"))
    assert len(backend.calls) == 1 and sleeps == []


def test_gives_up_after_max_retries():
    backend = FakeBackend([ApiError(503)])
    svc, _ = make(backend, llm_max_retries=2)
    with pytest.raises(LLMError):
        asyncio.run(svc.generate_text("p"))
    assert len(backend.calls) == 3


def test_invalid_json_gets_one_repair_attempt():
    backend = FakeBackend(["not json", GOOD])
    svc, _ = make(backend)
    res = asyncio.run(svc.generate_structured("p", Out))
    assert res.data.count == 2 and len(backend.calls) == 2
    assert "not valid" in backend.calls[1]


def test_invalid_json_twice_raises():
    svc, _ = make(FakeBackend(["nope"]))
    with pytest.raises(LLMOutputError):
        asyncio.run(svc.generate_structured("p", Out))


def test_markdown_fences_are_stripped():
    svc, _ = make(FakeBackend(["```json\n" + GOOD + "\n```"]))
    assert asyncio.run(svc.generate_structured("p", Out)).data.name == "x"


def test_no_backend_misses_raise_but_cache_hits_work():
    cache = InMemoryLLMCache()
    primed, _ = make(FakeBackend(["hello"]), cache)
    asyncio.run(primed.generate_text("p"))
    offline, _ = make(None, cache)
    assert asyncio.run(offline.generate_text("p")).cached is True
    with pytest.raises(LLMConfigError):
        asyncio.run(offline.generate_text("other"))


def test_token_usage_is_logged(caplog):
    caplog.set_level(logging.INFO)
    svc, _ = make(FakeBackend(["hello"]))
    asyncio.run(svc.generate_text("p", prompt_id="demo@v1"))
    assert any("llm_call" in r.message and "in=10" in r.message and "demo@v1" in r.message for r in caplog.records)


def test_is_retryable():
    assert is_retryable(ApiError(503)) and is_retryable(asyncio.TimeoutError())
    assert not is_retryable(ApiError(400)) and not is_retryable(ValueError("x"))