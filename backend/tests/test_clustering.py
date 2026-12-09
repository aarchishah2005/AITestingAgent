import pytest

from app.services.features import build_summary, cluster_codemap
from app.services.features.clustering import name_key, route_key, url_segments
from app.services.parser import build_codemap
from tests.fixture_app import FULLSTACK_APP


@pytest.fixture
def cm(tmp_path, write_tree):
    write_tree(tmp_path, FULLSTACK_APP)
    return build_codemap("proj", tmp_path)


def test_key_helpers():
    assert name_key("userController") == "user" and name_key("UserList") == "user"
    assert name_key("useUsers") == "user" and name_key("OrderSchema") == "order"
    assert name_key("db") is None and name_key("App") is None
    assert route_key("/api/v1/categories/:id") == "category" and route_key("/") is None
    assert url_segments("http://x.io/api/users/{id}?a=1") == ["api", "users", "*"]


def test_clusters_from_fixture(cm):
    result = cluster_codemap(cm)
    clusters = {c.key: c for c in result.clusters}
    assert set(clusters) == {"user", "order", "health"}

    user = clusters["user"]
    assert {
        "backend/routes/users.js", "backend/controllers/userController.js", "backend/services/userService.js",
        "backend/models/User.js", "frontend/src/components/UserList.jsx", "frontend/src/components/UserCard.jsx",
        "frontend/src/hooks/useUsers.js", "backend/middleware/auth.js", "frontend/src/api/client.js",
    } <= user.files
    assert len(user.routes) == 5 and user.api_links == {"order"}  # UserList fetches /api/orders

    order = clusters["order"]
    assert {"backend/models/Order.ts", "backend/services/orderService.js", "backend/routes/orders.js"} <= order.files
    assert len(order.routes) == 2


def test_entry_and_cross_cutting_files_are_shared(cm):
    shared = set(cluster_codemap(cm).shared_files)
    assert {
        "backend/server.js", "backend/db.js", "backend/routes/api.js",
        "frontend/src/App.jsx", "frontend/src/main.jsx",
    } <= shared


def test_tests_and_configs_are_ignored(tmp_path, write_tree):
    write_tree(
        tmp_path,
        {
            "package.json": "{}",
            "src/userService.js": "exports.a = 1;",
            "src/userService.test.js": "test('x', () => {});",
            "vite.config.js": "export default {}",
        },
    )
    result = cluster_codemap(build_codemap("p", tmp_path))
    all_files = {f for c in result.clusters for f in c.files} | set(result.shared_files)
    assert all_files == {"src/userService.js"}


def test_summary_is_compact_and_has_no_source(cm):
    summary = build_summary(cm, cluster_codemap(cm))
    assert "GET /api/users -> ctrl.listUsers" in summary.text
    assert "User(name!,email!" in summary.text
    assert "SELECT" in summary.text and "module.exports" not in summary.text
    assert len(summary.text) < 6000 and summary.file_hashes