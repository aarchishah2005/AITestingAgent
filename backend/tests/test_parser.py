import hashlib

import pytest

from app.services.parser import build_codemap
from tests.fixture_app import FULLSTACK_APP


@pytest.fixture
def root(tmp_path, write_tree):
    write_tree(tmp_path, FULLSTACK_APP)
    return tmp_path


@pytest.fixture
def cm(root):
    return build_codemap("proj", root)


def test_routes_with_mount_prefixes_resolved(cm):
    got = {(r.method, r.full_path) for r in cm.routes}
    assert got == {
        ("GET", "/health"),
        ("GET", "/api/users"),
        ("GET", "/api/users/:id"),
        ("POST", "/api/users"),
        ("GET", "/api/users/:id/orders"),
        ("POST", "/api/users/:id/orders"),
        ("GET", "/api/orders"),
        ("DELETE", "/api/orders/:id"),
    }


def test_route_handler_and_middleware(cm):
    post = next(r for r in cm.routes if r.method == "POST" and r.full_path == "/api/users")
    assert post.handler == "ctrl.createUser"
    assert post.middleware == ["requireAuth", "validate()"]
    assert (post.file, post.router) == ("backend/routes/users.js", "router")
    chained = next(r for r in cm.routes if r.method == "POST" and r.full_path.endswith("/orders") and "users" in r.full_path)
    assert chained.middleware == ["requireAuth"] and chained.handler == "ctrl.createUserOrder"
    inline = next(r for r in cm.routes if r.full_path == "/health")
    assert inline.handler == "<inline>"


def test_mounts(cm):
    got = sorted((m.file, m.prefix, m.target_file) for m in cm.mounts)
    assert got == sorted(
        [
            ("backend/server.js", "/api", "backend/routes/api.js"),
            ("backend/routes/api.js", "/users", "backend/routes/users.js"),
            ("backend/routes/api.js", "/orders", "backend/routes/orders.js"),
        ]
    )


def test_controllers_and_services(cm):
    assert {c.file for c in cm.controllers} == {"backend/controllers/userController.js"}
    names = {f.name for f in cm.controllers[0].functions}
    assert {"listUsers", "getUser", "createUser"} <= names
    assert {s.file for s in cm.services} == {
        "backend/services/userService.js",
        "backend/services/orderService.js",
    }
    user_service = next(s for s in cm.services if s.name == "userService")
    assert {f.name for f in user_service.functions} == {"findUsers", "removeUser"}


def test_mongoose_models(cm):
    models = {m.name: m for m in cm.models}
    assert set(models) == {"User", "Order"}
    user = {f.name: f for f in models["User"].fields}
    assert (user["email"].type, user["email"].required, user["email"].unique) == ("String", True, True)
    assert user["tags"].is_array and user["tags"].type == "String"
    assert "profile.bio" in user and "profile.avatar" in user
    assert user["orders"].ref == "Order" and user["orders"].is_array and user["orders"].type == "ObjectId"
    assert {(r.field, r.ref) for r in models["User"].refs} == {("orders", "Order"), ("manager", "User")}
    order = {f.name: f for f in models["Order"].fields}
    assert order["user"].ref == "User" and order["user"].required
    assert order["total"].type == "Number"
    assert models["Order"].file == "backend/models/Order.ts" and models["Order"].schema_var == "OrderSchema"


def test_mysql_queries(cm):
    got = {(q.file, q.operation, tuple(q.tables), q.dynamic) for q in cm.sql_queries}
    assert got == {
        ("backend/services/userService.js", "SELECT", ("users",), False),
        ("backend/services/userService.js", "DELETE", ("users",), True),
        ("backend/services/orderService.js", "SELECT", ("orders", "users"), False),
    }
    select = next(q for q in cm.sql_queries if q.operation == "SELECT" and q.tables == ["users"])
    assert select.function == "findUsers"


def test_react_components(cm):
    comps = {c.name: c for c in cm.components}
    assert set(comps) == {"App", "UserList", "UserCard"}
    ul = comps["UserList"]
    assert ul.props == ["title", "onSelect"]
    assert set(ul.hooks) == {"useState", "useEffect", "useUsers"}
    assert [(c.name, c.file) for c in ul.children] == [("UserCard", "frontend/src/components/UserCard.jsx")]
    assert {(a.client, a.method, a.url) for a in ul.api_calls} == {
        ("fetch", "GET", "/api/orders"),
        ("axios", "DELETE", "/api/users/{id}"),
    }
    assert comps["UserCard"].props == ["user", "onSelect"]
    assert comps["UserCard"].is_default_export
    assert comps["App"].children[0].file == "frontend/src/components/UserList.jsx"


def test_custom_hooks_and_api_calls(cm):
    assert [h.name for h in cm.hooks] == ["useUsers"]
    hook = cm.hooks[0]
    assert set(hook.hooks_used) == {"useState", "useEffect"}
    assert [(a.client, a.method, a.url) for a in hook.api_calls] == [("api", "GET", "/api/users")]
    assert {(a.client, a.method, a.url) for a in cm.api_calls} == {
        ("fetch", "GET", "/api/orders"),
        ("axios", "DELETE", "/api/users/{id}"),
        ("api", "GET", "/api/users"),
    }


def test_dependency_graph_and_externals(cm):
    edges = {(e.source, e.target) for e in cm.dependency_graph}
    assert ("frontend/src/App.jsx", "frontend/src/components/UserList.jsx") in edges
    assert ("backend/routes/orders.js", "backend/services/orderService.js") in edges
    assert {"express", "mongoose", "mysql2", "react", "axios"} <= set(cm.external_packages)
    assert "fs" not in cm.external_packages


def test_hashes_and_fingerprint_are_stable(root, cm):
    info = next(f for f in cm.files if f.path == "backend/server.js")
    assert info.hash == hashlib.sha256((root / "backend/server.js").read_bytes()).hexdigest()
    assert build_codemap("proj", root).fingerprint == cm.fingerprint
    (root / "backend/server.js").write_text("// changed")
    assert build_codemap("proj", root).fingerprint != cm.fingerprint
    assert cm.warnings == []


def test_roles(cm):
    roles = {f.path: f.role for f in cm.files}
    assert roles["backend/models/User.js"] == "model"
    assert roles["backend/routes/users.js"] == "route"
    assert roles["frontend/src/hooks/useUsers.js"] == "hook"
    assert roles["frontend/src/components/UserList.jsx"] == "component"


def test_typescript_express_default_export_prefix(tmp_path, write_tree):
    write_tree(
        tmp_path,
        {
            "src/app.ts": "import express from 'express';\nimport usersRouter from './users';\n"
            "const app = express();\napp.use('/v1', usersRouter);\nexport default app;\n",
            "src/users.ts": "import { Router, Request, Response } from 'express';\n"
            "const r = Router();\nconst auth = (q: Request, s: Response, n: () => void) => n();\n"
            "r.get('/me', auth, (q: Request, s: Response) => s.json({}));\nexport default r;\n",
        },
    )
    cm = build_codemap("p", tmp_path)
    assert [(r.method, r.full_path, r.middleware, r.handler) for r in cm.routes] == [
        ("GET", "/v1/me", ["auth"], "<inline>")
    ]


def test_tsx_component_with_typed_props(tmp_path, write_tree):
    write_tree(
        tmp_path,
        {
            "src/Badge.tsx": "import React from 'react';\ninterface P { text: string }\n"
            "export const Badge: React.FC<P> = ({ text }: P) => <span>{text}</span>;\n"
        },
    )
    cm = build_codemap("p", tmp_path)
    assert [(c.name, c.props) for c in cm.components] == [("Badge", ["text"])]


def test_broken_file_does_not_crash(tmp_path, write_tree):
    write_tree(tmp_path, {"a.js": "function ((( {", "b.js": "const x = 1;"})
    cm = build_codemap("p", tmp_path)
    assert len(cm.files) == 2
    assert any("Syntax errors in a.js" in w for w in cm.warnings)