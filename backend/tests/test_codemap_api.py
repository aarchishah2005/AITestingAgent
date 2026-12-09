import pytest

from app.api.codemap import get_codemap_repo
from app.main import app
from tests.fixture_app import FULLSTACK_APP

ZIP = "application/zip"


class InMemoryCodeMapRepo:
    def __init__(self):
        self.docs = {}

    async def save(self, project_id, codemap, expires_at):
        self.docs[project_id] = {
            "_id": project_id,
            "fingerprint": codemap["fingerprint"],
            "stats": codemap["stats"],
            "warning_count": len(codemap["warnings"]),
            "codemap": codemap,
            "expires_at": expires_at,
        }

    async def get(self, project_id):
        return self.docs.get(project_id)


@pytest.fixture
def cm_api(api):
    client, settings = api  # `api` fixture clears dependency_overrides on teardown
    store = InMemoryCodeMapRepo()
    app.dependency_overrides[get_codemap_repo] = lambda: store
    return client, settings, store


def test_analyze_then_get_codemap(cm_api, build_zip):
    client, _, store = cm_api
    up = client.post("/api/projects/upload", files={"file": ("app.zip", build_zip(dict(FULLSTACK_APP)), ZIP)})
    assert up.status_code == 201
    pid = up.json()["projectId"]

    assert client.get(f"/api/projects/{pid}/codemap").status_code == 404

    res = client.post(f"/api/projects/{pid}/analyze")
    assert res.status_code == 200
    body = res.json()
    assert body["cached"] is False and body["stats"]["routes"] == 8 and body["stats"]["models"] == 2
    assert pid in store.docs

    got = client.get(f"/api/projects/{pid}/codemap")
    assert got.status_code == 200
    data = got.json()
    assert len(data["routes"]) == 8
    assert {"fullPath", "handler", "middleware"} <= set(data["routes"][0])
    assert data["fingerprint"] == body["fingerprint"]

    assert client.post(f"/api/projects/{pid}/analyze").json()["cached"] is True
    assert client.post(f"/api/projects/{pid}/analyze?force=true").json()["cached"] is False


def test_analyze_unknown_project(cm_api):
    client, _, _ = cm_api
    assert client.post(f"/api/projects/{'0' * 32}/analyze").status_code == 404