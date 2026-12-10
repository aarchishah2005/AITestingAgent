import pytest

from app.api.agents import get_sandbox
from app.api.codemap import get_codemap_repo
from app.api.features import get_feature_repo, get_llm
from app.main import app
from app.services.llm.service import LLMService
from tests.agent_fakes import FakeSandbox, echo_handler
from tests.fakes import InMemoryFeatureRepo, InMemoryLLMCache
from tests.fixture_app import FULLSTACK_APP
from tests.test_codemap_api import InMemoryCodeMapRepo

ZIP = "application/zip"


@pytest.fixture
def agents_api(api, build_zip):
    client, settings = api
    sandbox = FakeSandbox(echo_handler("[]"))
    cm_store = InMemoryCodeMapRepo()
    feature_store = InMemoryFeatureRepo()
    llm = LLMService(None, InMemoryLLMCache(), settings)  # not configured
    app.dependency_overrides[get_codemap_repo] = lambda: cm_store
    app.dependency_overrides[get_feature_repo] = lambda: feature_store
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_sandbox] = lambda: sandbox
    up = client.post("/api/projects/upload", files={"file": ("a.zip", build_zip(dict(FULLSTACK_APP)), ZIP)})
    return client, up.json()["projectId"], sandbox


def test_run_static_agent_returns_contract_shape(agents_api):
    client, pid, sandbox = agents_api
    res = client.post(f"/api/projects/{pid}/agents/static/run")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {"agent", "status", "issues", "metrics"} and body["agent"] == "static"
    assert body["status"] in ("passed", "failed")
    assert sandbox.calls and sandbox.calls[0]["install"] is True
    for issue in body["issues"]:
        assert set(issue) == {"severity", "file", "line", "title", "evidence", "suggestedFix"}


def test_scope_is_validated_and_applied(agents_api):
    client, pid, sandbox = agents_api
    bad = client.post(f"/api/projects/{pid}/agents/static/run", json={"scopeFiles": ["../etc/passwd"]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_scope"
    ok = client.post(f"/api/projects/{pid}/agents/static/run", json={"scopeFiles": ["backend/server.js"]})
    assert ok.status_code == 200
    assert ok.json()["metrics"]["scope_files"] == 1


def test_unknown_agent_and_not_applicable(agents_api):
    client, pid, _ = agents_api
    assert client.post(f"/api/projects/{pid}/agents/ghost/run").status_code == 404
    res = client.post(f"/api/projects/{pid}/agents/unit_test/run")
    assert res.status_code == 409 and res.json()["detail"]["code"] == "not_applicable"


def test_list_agents(agents_api):
    client, pid, _ = agents_api
    got = {a["name"]: a for a in client.get(f"/api/projects/{pid}/agents").json()}
    assert got["static"]["applicable"] is True
    assert got["unit_test"]["applicable"] is False and "Gemini" in got["unit_test"]["reason"]