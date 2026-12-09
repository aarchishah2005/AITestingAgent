from pathlib import Path

from app.services.analyzer import _script_entries, analyze_workspace
from app.services.zip_extractor import ExtractionLimits, extract_zip

LIMITS = ExtractionLimits(max_files=100, max_total_bytes=1_000_000, max_file_bytes=500_000)


def _module(stack, path):
    return next(m for m in stack.modules if m.path == path)


def test_analyzes_sample_fixture(tmp_path, sample_zip):
    zip_path = tmp_path / "s.zip"
    zip_path.write_bytes(sample_zip)
    workspace = tmp_path / "ws"
    extract_zip(zip_path, workspace, LIMITS)

    stack = analyze_workspace(workspace)

    assert stack.root_dir == "sample-app"  # wrapper folder resolved
    assert stack.frontend_dir == "frontend"
    assert stack.backend_dir == "backend"
    assert stack.is_monorepo is True
    assert set(stack.package_managers) == {"npm", "pnpm"}
    assert set(stack.languages) == {"ts", "js"}
    assert set(stack.frameworks) == {"react", "vite", "express"}
    assert {(d.kind, d.driver) for d in stack.databases} == {("mongodb", "mongoose"), ("mysql", "mysql2")}
    assert stack.file_stats.total_files == 12
    assert stack.warnings == []

    fe = _module(stack, "frontend")
    assert (fe.role, fe.language, fe.package_manager) == ("frontend", "ts", "pnpm")
    assert fe.frameworks == ["react", "vite"]
    assert "frontend/src/main.tsx" in fe.entry_files and "frontend/index.html" in fe.entry_files
    assert fe.test_tools == ["vitest"]

    be = _module(stack, "backend")
    assert (be.role, be.language, be.package_manager) == ("backend", "js", "npm")
    assert be.entry_files == ["backend/server.js"]
    assert be.scripts["start"] == "node server.js"
    assert be.test_tools == ["jest", "supertest"]


def test_single_fullstack_module(tmp_path, write_tree):
    write_tree(
        tmp_path,
        {
            "package.json": '{"name":"mono","dependencies":{"express":"4","react":"18","mysql":"2"}}',
            "yarn.lock": "",
            "server.js": "",
            "src/main.jsx": "",
        },
    )
    stack = analyze_workspace(tmp_path)
    assert stack.frontend_dir == "." and stack.backend_dir == "."
    assert stack.modules[0].role == "fullstack"
    assert stack.modules[0].package_manager == "yarn"
    assert stack.databases[0].kind == "mysql"
    assert {"server.js", "src/main.jsx"} <= set(stack.modules[0].entry_files)


def test_no_package_json_gives_warning(tmp_path, write_tree):
    write_tree(tmp_path, {"README.md": "hi"})
    stack = analyze_workspace(tmp_path)
    assert stack.modules == []
    assert any("No package.json" in w for w in stack.warnings)


def test_invalid_package_json_is_reported_not_raised(tmp_path, write_tree):
    write_tree(tmp_path, {"package.json": "{ not json"})
    stack = analyze_workspace(tmp_path)
    assert any("Invalid package.json" in w for w in stack.warnings)


def test_main_field_cannot_escape_workspace(tmp_path, write_tree):
    root = tmp_path / "ws"
    write_tree(root, {"package.json": '{"main":"../outside.js","dependencies":{"express":"4"}}'})
    (tmp_path / "outside.js").write_text("// outside")
    stack = analyze_workspace(root)
    assert stack.modules[0].entry_files == []


def test_script_entry_parsing():
    assert _script_entries("nodemon --watch src server.js") == ["server.js"]
    assert _script_entries("tsc && node dist/index.js") == ["dist/index.js"]
    assert _script_entries("vite") == []