from app.services.parser.resolver import join_paths, resolve_import


def test_join_paths():
    assert join_paths("/api/", "/users", "/") == "/api/users"
    assert join_paths("", "/") == "/"
    assert join_paths("/a", "b/") == "/a/b"
    assert join_paths("", "/:id") == "/:id"


def test_resolve_import():
    known = {"src/a.ts", "src/lib/index.ts", "src/x.tsx", "src/y.js", "src/style.css"}
    assert resolve_import("src/main.ts", "./a.js", known) == "src/a.ts"  # TS-style .js specifier
    assert resolve_import("src/main.ts", "./lib", known) == "src/lib/index.ts"
    assert resolve_import("src/main.ts", "./x", known) == "src/x.tsx"
    assert resolve_import("src/main.ts", "./y", known) == "src/y.js"
    assert resolve_import("src/main.ts", "./style.css", known) == "src/style.css"
    assert resolve_import("src/main.ts", "react", known) is None
    assert resolve_import("src/main.ts", "../../outside", known) is None