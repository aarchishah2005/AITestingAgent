"""Static Project Analyzer: facts only, no LLM."""

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.models.stack import DatabaseUsage, FileStats, ModuleProfile, StackProfile

IGNORED_DIRS = frozenset(
    {"node_modules", ".git", "dist", "build", "coverage", ".next", ".cache", "__macosx"}
)
MAX_DEPTH = 4
TS_EXTS = frozenset({".ts", ".tsx", ".mts", ".cts"})
JS_EXTS = frozenset({".js", ".jsx", ".mjs", ".cjs"})
CONFIG_FILE_RE = re.compile(r"\.config\.[cm]?[jt]s$")
SRC_RE = re.compile(r"\.[cm]?[jt]sx?$")
LOCKFILES = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("package-lock.json", "npm"),
    ("npm-shrinkwrap.json", "npm"),
    ("bun.lockb", "bun"),
    ("bun.lock", "bun"),
)
PACKAGE_MANAGERS = frozenset({"npm", "yarn", "pnpm", "bun"})
DB_DRIVERS = {"mongoose": "mongodb", "mongodb": "mongodb", "mysql2": "mysql", "mysql": "mysql"}
TEST_TOOLS = frozenset({"jest", "vitest", "mocha", "supertest", "cypress", "playwright", "@playwright/test"})
RUNNERS = frozenset({"node", "nodemon", "ts-node", "tsx", "ts-node-dev", "babel-node"})
FRONTEND_DIR_HINTS = frozenset({"frontend", "client", "web", "ui"})
BACKEND_DIR_HINTS = frozenset({"backend", "server", "api"})
BACKEND_ENTRY_NAMES = ("server", "app", "index", "main")
BACKEND_ENTRY_EXTS = (".ts", ".js", ".mjs", ".cjs")
FRONTEND_ENTRIES = (
    "index.html",
    "src/main.tsx", "src/main.jsx", "src/main.ts", "src/main.js",
    "src/index.tsx", "src/index.jsx", "src/index.ts", "src/index.js",
)


def resolve_project_root(workspace: Path) -> Path:
    """Descend through single wrapper folders (e.g. my-app/ inside the ZIP)."""
    current = workspace
    for _ in range(3):
        entries = [p for p in current.iterdir() if p.name.lower() not in IGNORED_DIRS]
        files = [p for p in entries if p.is_file()]
        dirs = [p for p in entries if p.is_dir() and not p.is_symlink()]
        if not files and len(dirs) == 1:
            current = dirs[0]
            continue
        break
    return current


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _scan(root: Path) -> tuple[set[Path], list[Path]]:
    package_dirs: set[Path] = set()
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        if len(current.relative_to(root).parts) >= MAX_DEPTH:
            dirnames[:] = []
        else:
            dirnames[:] = sorted(d for d in dirnames if d.lower() not in IGNORED_DIRS)
        if "package.json" in filenames:
            package_dirs.add(current)
        files.extend(current / name for name in filenames)
    return package_dirs, files


def _owner(path: Path, module_dirs: set[Path], root: Path) -> Path | None:
    for parent in path.parents:
        if parent in module_dirs:
            return parent
        if parent == root:
            break
    return None


def _count_sources(
    files: list[Path], module_dirs: set[Path], root: Path
) -> tuple[dict[Path, dict[str, int]], Counter[str]]:
    counts: dict[Path, dict[str, int]] = {d: {"ts": 0, "js": 0} for d in module_dirs}
    by_ext: Counter[str] = Counter()
    for f in files:
        ext = f.suffix.lower()
        by_ext[ext or "(none)"] += 1
        name = f.name.lower()
        if CONFIG_FILE_RE.search(name) or name.endswith(".d.ts"):
            continue
        kind = "ts" if ext in TS_EXTS else "js" if ext in JS_EXTS else None
        if kind and (owner := _owner(f, module_dirs, root)) is not None:
            counts[owner][kind] += 1
    return counts, by_ext


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _deps(pkg: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        value = pkg.get(key)
        if isinstance(value, dict):
            out.update(k for k in value if isinstance(k, str))
    return out


def _detect_pm(mod_dir: Path, root: Path, pkg: dict[str, Any]) -> str:
    current = mod_dir
    while True:
        for lockfile, pm in LOCKFILES:
            if (current / lockfile).is_file():
                return pm
        if current == root or current == current.parent:
            break
        current = current.parent
    field = pkg.get("packageManager")
    if isinstance(field, str):
        name = field.split("@")[0]
        if name in PACKAGE_MANAGERS:
            return name
    return "npm"


def _language(ts: int, js: int, has_tsconfig: bool, deps: set[str]) -> str:
    if ts and js:
        return "mixed"
    if ts:
        return "ts"
    if js:
        return "js"
    return "ts" if has_tsconfig or "typescript" in deps else "js"


def _script_entries(command: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"&&|\|\||;", command):
        tokens = part.split()
        for i, token in enumerate(tokens):
            if token not in RUNNERS:
                continue
            for j in range(i + 1, len(tokens)):
                cur = tokens[j]
                if cur.startswith("-") or tokens[j - 1].startswith("-"):
                    continue
                if SRC_RE.search(cur):
                    out.append(cur)
                    break
    return out


def _entry_files(mod_dir: Path, root: Path, pkg: dict[str, Any], role: str) -> list[str]:
    root_resolved = root.resolve()
    found: list[str] = []

    def add(rel: str) -> None:
        try:
            resolved = (mod_dir / rel).resolve()
        except (OSError, RuntimeError):
            return
        if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
            return
        value = resolved.relative_to(root_resolved).as_posix()
        if value not in found:
            found.append(value)

    main = pkg.get("main")
    if isinstance(main, str):
        add(main)
    scripts = pkg.get("scripts")
    if isinstance(scripts, dict):
        for key in ("start", "dev", "serve"):
            cmd = scripts.get(key)
            if isinstance(cmd, str):
                for entry in _script_entries(cmd):
                    add(entry)
    if role in ("backend", "fullstack", "unknown"):
        for prefix in ("", "src/"):
            for name in BACKEND_ENTRY_NAMES:
                for ext in BACKEND_ENTRY_EXTS:
                    add(f"{prefix}{name}{ext}")
    if role in ("frontend", "fullstack", "unknown"):
        for candidate in FRONTEND_ENTRIES:
            add(candidate)
    return found


def _analyze_module(
    root: Path, mod_dir: Path, pkg: dict[str, Any], counts: dict[str, int]
) -> ModuleProfile:
    deps = _deps(pkg)
    rel = _rel(mod_dir, root)
    drivers = sorted(deps & DB_DRIVERS.keys())

    is_front = bool(deps & {"react", "react-dom", "vite"})
    is_back = "express" in deps or bool(drivers)
    role = "fullstack" if is_front and is_back else "frontend" if is_front else "backend" if is_back else "unknown"
    if role == "unknown" and mod_dir != root:
        hint = mod_dir.name.lower()
        role = "frontend" if hint in FRONTEND_DIR_HINTS else "backend" if hint in BACKEND_DIR_HINTS else "unknown"

    frameworks = [fw for fw in ("react", "vite", "express") if fw in deps]
    if role in ("backend", "fullstack") and "express" not in deps:
        frameworks.append("node")

    scripts = pkg.get("scripts")
    clean_scripts = (
        {k: v for k, v in scripts.items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(scripts, dict)
        else {}
    )
    name = pkg.get("name")
    return ModuleProfile(
        path=rel,
        name=name if isinstance(name, str) else None,
        role=role,
        package_manager=_detect_pm(mod_dir, root, pkg),
        language=_language(counts["ts"], counts["js"], (mod_dir / "tsconfig.json").is_file(), deps),
        frameworks=frameworks,
        databases=[DatabaseUsage(kind=DB_DRIVERS[d], driver=d, module_dir=rel) for d in drivers],
        entry_files=_entry_files(mod_dir, root, pkg, role),
        scripts=clean_scripts,
        test_tools=sorted(deps & TEST_TOOLS),
        dependencies=sorted(deps),
        ts_file_count=counts["ts"],
        js_file_count=counts["js"],
    )


def _pick(modules: list[ModuleProfile], *roles: str) -> str | None:
    for role in roles:
        for module in modules:
            if module.role == role:
                return module.path
    return None


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def analyze_workspace(workspace: Path) -> StackProfile:
    root = resolve_project_root(workspace)
    package_dirs, files = _scan(root)
    counts, by_ext = _count_sources(files, package_dirs, root)

    warnings: list[str] = []
    modules: list[ModuleProfile] = []
    root_pkg: dict[str, Any] | None = None
    ordered = sorted(package_dirs, key=lambda p: (len(p.relative_to(root).parts), p.as_posix()))
    for mod_dir in ordered:
        pkg = _read_json(mod_dir / "package.json")
        if pkg is None:
            warnings.append(f"Invalid package.json in '{_rel(mod_dir, root)}'.")
            continue
        if mod_dir == root:
            root_pkg = pkg
        modules.append(_analyze_module(root, mod_dir, pkg, counts[mod_dir]))

    frontend_dir = _pick(modules, "frontend", "fullstack")
    backend_dir = _pick(modules, "backend", "fullstack")
    if not modules:
        warnings.append("No package.json found; stack could not be detected.")
    elif frontend_dir is None and backend_dir is None:
        warnings.append("No supported frontend/backend framework detected (React, Vite, Express).")

    databases: dict[tuple[str, str], DatabaseUsage] = {}
    for module in modules:
        for db in module.databases:
            databases.setdefault((db.kind, db.driver), db)

    detected = [m for m in modules if m.role != "unknown"]
    return StackProfile(
        root_dir=_rel(root, workspace),
        frontend_dir=frontend_dir,
        backend_dir=backend_dir,
        is_monorepo=len(detected) > 1 or bool(root_pkg and root_pkg.get("workspaces")),
        modules=modules,
        package_managers=_unique([m.package_manager for m in modules]),
        languages=_unique([m.language for m in modules]),
        frameworks=_unique([fw for m in modules for fw in m.frameworks]),
        databases=list(databases.values()),
        file_stats=FileStats(total_files=len(files), by_extension=dict(by_ext.most_common(15))),
        warnings=warnings,
    )