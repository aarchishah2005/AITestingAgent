import pytest

from app.api.codemap import get_codemap_repo
from app.api.features import get_feature_repo, get_llm
from app.main import app
from app.services.llm.service import LLMService
from tests.fakes import FakeBackend, InMemoryFeatureRepo, InMemoryLLMCache
from tests.fixture_app import FULLSTACK_APP
from tests.test_codemap_api import InMemoryCodeMapRepo
from tests.test_feature_detector import feat, plan

ZIP = "application/zip"


@pytest.fixture
def feat_api(api):
    client, settings = api  # `api` fixture clears dependency_overrides on teardown
    cm_store = InMemoryCodeMapRepo()
    backend = FakeBackend([plan([feat("User Management", ["user"]), feat("Order Management", ["order"])], ["health"])])
    llm = LLMService(backend, InMemoryLLMCache(), settings)
    repo = InMemoryFeatureRepo()
    app.dependency_overrides[get_codemap_repo] = lambda: cm_store
    app.dependency_overrides[get_feature_repo] = lambda: repo
    app.dependency_overrides[get_llm] = lambda: llm
    return client, cm_store, backend


def test_uml_start_then_features(feat_api, build_zip):
    client, cm_store, backend = feat_api
    up = client.post("/api/projects/upload", files={"file": ("app.zip", build_zip(dict(FULLSTACK_APP)), ZIP)})
    pid = up.json()["projectId"]
    assert client.get(f"/api/projects/{pid}/features").status_code == 404

    res = client.post(f"/api/projects/{pid}/uml/start")
    assert res.status_code == 200
    body = res.json()
    assert pid in cm_store.docs  # analyze ran automatically
    assert [f["name"] for f in body["features"]] == ["User Management", "Order Management"]
    user = body["features"][0]
    assert user["models"] == ["User"] and len(user["routes"]) == 5 and user["fileCount"] == len(user["files"])
    assert body["source"] == "llm" and body["shared"]["files"]

    got = client.get(f"/api/projects/{pid}/features")
    assert got.status_code == 200 and got.json()["fingerprint"] == body["fingerprint"]

    client.post(f"/api/projects/{pid}/uml/start")  # stored result reused
    client.post(f"/api/projects/{pid}/uml/start?force=true")  # re-detect: LLM cache still hits
    assert len(backend.calls) == 1


def test_uml_start_unknown_project(feat_api):
    client, _, _ = feat_api
    assert client.post(f"/api/projects/{'0' * 32}/uml/start").status_code == 404