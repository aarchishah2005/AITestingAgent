import json

import pytest

from app.api.codemap import get_codemap_repo
from app.api.features import get_feature_repo, get_llm
from app.api.uml import get_purger, get_session_repo, get_uml_repo
from app.main import app
from app.services.llm.service import LLMService
from tests.fakes import FakeBackend, InMemoryFeatureRepo, InMemoryLLMCache
from tests.fixture_app import FULLSTACK_APP
from tests.test_codemap_api import InMemoryCodeMapRepo
from tests.test_feature_detector import feat, plan

ZIP = "application/zip"


class FakeUmlRepo:
    def __init__(self):
        self.docs = {}

    async def save(self, project_id, feature_id, response, fingerprint, expires_at):
        self.docs[(project_id, feature_id)] = {"fingerprint": fingerprint, "response": response}

    async def get(self, project_id, feature_id):
        return self.docs.get((project_id, feature_id))


class FakeSessionRepo:
    def __init__(self):
        self.states = []

    async def set_state(self, project_id, state, feature_id=None):
        self.states.append((state, feature_id))


class FakePurger:
    def __init__(self):
        self.purged = []

    async def purge(self, project_id):
        self.purged.append(project_id)


@pytest.fixture
def uml_api(api):
    client, settings = api
    overview = json.dumps({"overview": "Users overview.", "key_flows": ["Create user"]})
    backend = FakeBackend([plan([feat("User Management", ["user"]), feat("Order Management", ["order"])], ["health"]), overview])
    llm = LLMService(backend, InMemoryLLMCache(), settings)
    stores = {"uml": FakeUmlRepo(), "sessions": FakeSessionRepo(), "purger": FakePurger()}
    cm_store = InMemoryCodeMapRepo()
    feature_store = InMemoryFeatureRepo()
    app.dependency_overrides[get_codemap_repo] = lambda: cm_store
    app.dependency_overrides[get_feature_repo] = lambda: feature_store
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_uml_repo] = lambda: stores["uml"]
    app.dependency_overrides[get_session_repo] = lambda: stores["sessions"]
    app.dependency_overrides[get_purger] = lambda: stores["purger"]
    return client, settings, stores


def upload(client, build_zip):
    res = client.post("/api/projects/upload", files={"file": ("app.zip", build_zip(dict(FULLSTACK_APP)), ZIP)})
    return res.json()["projectId"]


def test_generate_get_test_and_terminate(uml_api, build_zip):
    client, settings, stores = uml_api
    pid = upload(client, build_zip)
    assert client.post(f"/api/projects/{pid}/uml/start").status_code == 200

    res = client.post(f"/api/projects/{pid}/features/user-management/uml")
    assert res.status_code == 200
    body = res.json()
    assert body["overview"] == "Users overview." and body["featureName"] == "User Management"
    assert {d["type"] for d in body["diagrams"]} == {"class", "flowchart", "sequence"}
    assert stores["sessions"].states[-1] == ("uml_generated", "user-management")

    assert client.get(f"/api/projects/{pid}/features/user-management/uml").json()["fingerprint"] == body["fingerprint"]
    assert client.get(f"/api/projects/{pid}/features/order-management/uml").status_code == 404
    assert client.post(f"/api/projects/{pid}/features/ghost/uml").status_code == 404

    test = client.post(f"/api/projects/{pid}/features/user-management/test")
    assert test.status_code == 200 and test.json()["status"] == "not_implemented"
    assert stores["sessions"].states[-1] == ("test_requested", "user-management")

    assert (settings.workspaces_dir / pid).is_dir()
    done = client.post(f"/api/projects/{pid}/terminate")
    assert done.status_code == 200 and done.json()["status"] == "terminated"
    assert not (settings.workspaces_dir / pid).exists()
    assert stores["purger"].purged == [pid]
    assert client.get(f"/api/projects/{pid}").status_code == 410


def test_generate_before_detection_is_409(uml_api, build_zip):
    client, _, _ = uml_api
    pid = upload(client, build_zip)
    res = client.post(f"/api/projects/{pid}/features/user-management/uml")
    assert res.status_code == 409 and res.json()["detail"]["code"] == "features_not_ready"