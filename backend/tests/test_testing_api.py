import pytest

from app.agents.registry import registry
from app.api.agents import get_sandbox
from app.api.codemap import get_codemap_repo
from app.api.features import get_feature_repo, get_llm
from app.api.testing import get_manager, get_master, get_run_repo
from app.api.uml import get_session_repo
from app.main import app
from app.services.llm.service import LLMService
from app.services.testing import MasterAgent
from tests.agent_fakes import FakeSandbox, echo_handler
from tests.fakes import InMemoryFeatureRepo, InMemoryLLMCache
from tests.fixture_app import FULLSTACK_APP
from tests.run_fakes import FakeRunRepo, InlineManager, direct_runner
from tests.test_codemap_api import InMemoryCodeMapRepo
from tests.test_uml_api import FakeSessionRepo

ZIP = "application/zip"


@pytest.fixture
def testing_api(api, build_zip):
    client, settings = api
    cm_store, feature_store, run_repo = InMemoryCodeMapRepo(), InMemoryFeatureRepo(), FakeRunRepo()
    mgr, sessions = InlineManager(), FakeSessionRepo()
    llm = LLMService(None, InMemoryLLMCache(), settings)  # Gemini not configured: unit_test is skipped
    sandbox = FakeSandbox(echo_handler("[]"))
    master = MasterAgent(registry, runner=direct_runner)
    app.dependency_overrides[get_codemap_repo] = lambda: cm_store
    app.dependency_overrides[get_feature_repo] = lambda: feature_store
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_sandbox] = lambda: sandbox
    app.dependency_overrides[get_run_repo] = lambda: run_repo
    app.dependency_overrides[get_manager] = lambda: mgr
    app.dependency_overrides[get_master] = lambda: master
    app.dependency_overrides[get_session_repo] = lambda: sessions
    up = client.post("/api/projects/upload", files={"file": ("a.zip", build_zip(dict(FULLSTACK_APP)), ZIP)})
    return client, up.json()["projectId"], mgr, sessions


def test_run_get_latest_report_and_websocket(testing_api):
    client, pid, _, sessions = testing_api
    res = client.post(f"/api/projects/{pid}/testing/run")
    assert res.status_code == 202
    body = res.json()
    states = {a["name"]: a["state"] for a in body["agents"]}
    assert body["status"] == "completed" and states["unit_test"] == "skipped" and states["static"] in ("passed", "failed")
    assert body["report"]["summary"]["verdict"] in ("pass", "fail", "error")
    assert sessions.states[-1] == ("test_requested", None)

    rid = body["runId"]
    assert client.get(f"/api/projects/{pid}/testing/runs/{rid}").json()["runId"] == rid
    assert client.get(f"/api/projects/{pid}/testing/latest").json()["runId"] == rid
    md = client.get(f"/api/projects/{pid}/testing/runs/{rid}/report.md")
    assert md.status_code == 200 and md.text.startswith("# Bug & Fix report")

    with client.websocket_connect(f"/api/projects/{pid}/testing/runs/{rid}/ws") as ws:
        first = ws.receive_json()
    assert first["type"] == "snapshot" and first["run"]["status"] == "completed"


def test_validation_and_conflicts(testing_api):
    client, pid, mgr, _ = testing_api
    assert client.get(f"/api/projects/{pid}/testing/latest").status_code == 404
    assert client.get(f"/api/projects/{pid}/testing/runs/{'0' * 32}").status_code == 404
    bad = client.post(f"/api/projects/{pid}/testing/run", json={"agents": ["ghost"]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "unknown_agent"
    only = client.post(f"/api/projects/{pid}/testing/run", json={"agents": ["static"]})
    assert [a["name"] for a in only.json()["agents"]] == ["static"]
    mgr._active[pid] = "x"
    assert client.post(f"/api/projects/{pid}/testing/run").status_code == 409