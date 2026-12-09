import asyncio
import json

import pytest

from app.core.config import Settings
from app.services.features import FeatureDetector
from app.services.llm.service import LLMService
from app.services.parser import build_codemap
from tests.fakes import ApiError, FakeBackend, InMemoryLLMCache
from tests.fixture_app import FULLSTACK_APP

SETTINGS = Settings(_env_file=None, llm_max_retries=1)
USER_BACKEND = [
    "backend/routes/users.js", "backend/controllers/userController.js",
    "backend/services/userService.js", "backend/models/User.js",
]


@pytest.fixture
def cm(tmp_path, write_tree):
    write_tree(tmp_path, FULLSTACK_APP)
    return build_codemap("proj", tmp_path)


def detect(cm, backend):
    async def no_sleep(_: float) -> None:
        return None

    llm = None if backend is False else LLMService(backend, InMemoryLLMCache(), SETTINGS, sleep=no_sleep)
    return asyncio.run(FeatureDetector(llm, SETTINGS).detect(cm))


def plan(features, shared=(), note=""):
    return json.dumps({"features": features, "shared_cluster_ids": list(shared), "shared_note": note})


def feat(name, ids, files=()):
    return {"name": name, "description": f"{name} desc.", "cluster_ids": ids, "files": list(files)}


def test_llm_merge_and_shared(cm):
    res = detect(cm, FakeBackend([plan([feat("User Management", ["user"]), feat("Order Management", ["order"])], ["health"], "Health check")]))
    assert res.source == "llm" and res.model == "fake-model" and res.warnings == []
    assert [f.name for f in res.features] == ["User Management", "Order Management"]
    assert [f.id for f in res.features] == ["user-management", "order-management"]
    user = res.features[0]
    assert user.models == ["User"] and len(user.routes) == 5
    assert {"UserList", "UserCard"} <= set(user.components) and user.hooks == ["useUsers"]
    assert user.file_count == len(user.files)
    assert "backend/server.js" in res.shared.files and res.shared.note == "Health check"
    assert [r.path for r in res.shared.routes] == ["/health"]


def test_llm_split_cluster(cm):
    res = detect(cm, FakeBackend([plan([
        feat("User Accounts", ["user"], USER_BACKEND),
        feat("User Interface", ["user"]),
        feat("Orders", ["order", "health"]),
    ])]))
    accounts, ui, orders = res.features
    assert set(accounts.files) == set(USER_BACKEND) and len(accounts.routes) == 5
    assert "frontend/src/components/UserList.jsx" in ui.files and "backend/models/User.js" not in ui.files
    assert ui.routes == [] and len(orders.routes) == 3  # 2 order routes + GET /health


def test_uncovered_cluster_and_unknown_ids_are_handled(cm):
    res = detect(cm, FakeBackend([plan([feat("Users", ["user", "ghost"])], ["phantom"])]))
    names = {f.name for f in res.features}
    assert names == {"Users", "Order", "Health"}
    assert any("omitted" in w and "order" in w for w in res.warnings)
    assert any("phantom" in w for w in res.warnings)


def test_llm_failure_falls_back_to_heuristics(cm):
    res = detect(cm, FakeBackend([ApiError(500)]))
    assert res.source == "heuristic" and res.model is None
    assert {f.name for f in res.features} == {"User", "Order", "Health"}
    assert any("Gemini call failed" in w for w in res.warnings)


def test_no_api_key_falls_back_to_heuristics(cm):
    res = detect(cm, None)  # backend=None: not configured
    assert res.source == "heuristic" and any("not configured" in w for w in res.warnings)


def test_no_llm_object_at_all(cm):
    res = detect(cm, False)
    assert res.source == "heuristic" and len(res.features) == 3


def test_empty_project(tmp_path):
    res = asyncio.run(FeatureDetector(None, SETTINGS).detect(build_codemap("p", tmp_path)))
    assert res.features == [] and any("No routes" in w for w in res.warnings)