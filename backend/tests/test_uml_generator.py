import asyncio
import json

import pytest

from app.core.config import Settings
from app.services.features import FeatureDetector
from app.services.llm.service import LLMService
from app.services.parser import build_codemap
from app.services.uml import UmlGenerator
from tests.fakes import ApiError, FakeBackend, InMemoryLLMCache
from tests.fixture_app import FULLSTACK_APP

SETTINGS = Settings(_env_file=None, llm_max_retries=1)


@pytest.fixture
def ctx(tmp_path, write_tree):
    write_tree(tmp_path, FULLSTACK_APP)
    cm = build_codemap("proj", tmp_path)
    resp = asyncio.run(FeatureDetector(None, SETTINGS).detect(cm))
    return cm, next(f for f in resp.features if f.id == "user")


def generate(cm, feature, backend):
    async def no_sleep(_: float) -> None:
        return None

    llm = None if backend is None else LLMService(backend, InMemoryLLMCache(), SETTINGS, sleep=no_sleep)
    return asyncio.run(UmlGenerator(llm, SETTINGS).generate(cm, feature))


def test_llm_overview(ctx):
    cm, feature = ctx
    backend = FakeBackend([json.dumps({"overview": "Handles users.", "key_flows": ["List users", "Create user"]})])
    res = generate(cm, feature, backend)
    assert res.overview == "Handles users." and res.key_flows == ["List users", "Create user"]
    assert res.source == "llm" and res.model == "fake-model" and res.warnings == []
    assert {d.type for d in res.diagrams} == {"class", "flowchart", "sequence"}
    assert res.fingerprint == cm.fingerprint and res.feature_id == "user"
    assert "module.exports" not in backend.calls[0]  # no source code is sent


def test_llm_failure_keeps_static_diagrams(ctx):
    cm, feature = ctx
    res = generate(cm, feature, FakeBackend([ApiError(500)]))
    assert res.source == "heuristic" and len(res.diagrams) >= 3
    assert any("Gemini call failed" in w for w in res.warnings) and res.overview


def test_without_llm(ctx):
    cm, feature = ctx
    res = generate(cm, feature, None)
    assert res.source == "heuristic" and any("No LLM" in w for w in res.warnings)