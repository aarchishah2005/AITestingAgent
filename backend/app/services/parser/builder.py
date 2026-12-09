"""Project-level CodeMap builder."""

import hashlib
import os
import posixpath
from datetime import UTC, datetime
from pathlib import Path

from app.models.codemap import (
    CodeMap,
    ChildRef,
    ComponentInfo,
    ControllerInfo,
    FileInfo,
    GraphEdge,
    ServiceInfo,
)
from app.services.analyzer import IGNORED_DIRS
from app.services.parser.extractors import FileFacts, extract_file
from app.services.parser.resolver import resolve_import, resolve_routes
from app.services.parser.ts_utils import PARSEABLE_EXTS

NODE_BUILTINS = frozenset(
    {
        "fs", "path", "http", "https", "os", "crypto", "util", "stream", "events", "url",
        "child_process", "zlib", "net", "buffer", "assert", "querystring", "readline",
        "cluster", "tls", "dns", "worker_threads", "timers", "module", "process",
    }
)
_CACHE: dict[tuple[str, str], FileFacts] = {}  # (relative path, sha256) -> facts; never mutated
_CACHE_MAX = 4000


def _package_name(source: str) -> str | None:
    if source.startswith(("node:", ".", "/")):
        return None
    parts = source.split("/")
    name = "/".join(parts[:2]) if source.startswith("@") and len(parts) > 1 else parts[0]
    return None if name in NODE_BUILTINS else name


def _role(rel: str, f: FileFacts) -> str:
    if f.models:
        return "model"
    if f.components:
        return "component"
    if f.hooks and not f.routes:
        return "hook"
    if f.routes or f.mounts:
        return "route"
    parts = rel.lower().split("/")
    stem = parts[-1].rsplit(".", 1)[0]
    if "controller" in stem or "controllers" in parts[:-1]:
        return "controller"
    if "service" in stem or "services" in parts[:-1]:
        return "service"
    return "other"


def build_codemap(
    project_id: str, root: Path, root_dir: str = ".", max_parse_bytes: int = 1_000_000
) -> CodeMap:
    warnings: list[str] = []
    known: set[str] = set()
    parseable: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in IGNORED_DIRS)
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            if full.is_symlink():
                continue
            rel = full.relative_to(root).as_posix()
            known.add(rel)
            if full.suffix.lower() in PARSEABLE_EXTS and not fname.lower().endswith(".d.ts"):
                parseable.append((rel, full))

    by_file: dict[str, FileFacts] = {}
    for rel, full in parseable:
        try:
            if full.stat().st_size > max_parse_bytes:
                warnings.append(f"Skipped {rel}: larger than {max_parse_bytes} bytes.")
                continue
            data = full.read_bytes()
        except OSError as exc:
            warnings.append(f"Cannot read {rel}: {exc}")
            continue
        sha = hashlib.sha256(data).hexdigest()
        facts = _CACHE.get((rel, sha))
        if facts is None:
            try:
                facts = extract_file(rel, data, sha, full.suffix.lower())
            except Exception as exc:  # one bad file must not kill the analysis
                warnings.append(f"Failed to parse {rel}: {exc}")
                continue
            if len(_CACHE) >= _CACHE_MAX:
                _CACHE.clear()
            _CACHE[(rel, sha)] = facts
        if facts.info.has_syntax_errors:
            warnings.append(f"Syntax errors in {rel}; results may be partial.")
        by_file[rel] = facts

    files: list[FileInfo] = []
    edges: set[tuple[str, str]] = set()
    externals: set[str] = set()
    for rel, facts in by_file.items():
        resolved = []
        for imp in facts.info.imports:
            target = resolve_import(rel, imp.source, known)
            external = target is None and not imp.source.startswith(".")
            resolved.append(imp.model_copy(update={"resolved": target, "external": external}))
            if target:
                edges.add((rel, target))
            elif external and (pkg := _package_name(imp.source)):
                externals.add(pkg)
        files.append(facts.info.model_copy(update={"imports": resolved, "role": _role(rel, facts)}))

    routes, mounts = resolve_routes(by_file, known)

    controllers: list[ControllerInfo] = []
    services: list[ServiceInfo] = []
    components: list[ComponentInfo] = []
    for info in files:
        facts = by_file[info.path]
        if info.role in ("controller", "service"):
            funcs = [s for s in info.symbols if s.kind in ("function", "method")]
            exported = [s for s in funcs if s.exported]
            name = posixpath.splitext(posixpath.basename(info.path))[0]
            unit = (ControllerInfo if info.role == "controller" else ServiceInfo)(
                file=info.path, name=name, functions=exported or funcs
            )
            (controllers if info.role == "controller" else services).append(unit)  # type: ignore[arg-type]
        for draft in facts.components:
            local = {c.name for c in facts.components}
            children: list[ChildRef] = []
            for child in draft.children:
                head = child.split(".")[0]
                src = facts.bindings.get(head)
                target = resolve_import(info.path, src, known) if src else None
                children.append(ChildRef(name=child, file=target or (info.path if head in local else None)))
            components.append(
                ComponentInfo(
                    name=draft.name, file=draft.file, line=draft.line, end_line=draft.end_line,
                    kind=draft.kind, props=draft.props, hooks=draft.hooks, children=children,  # type: ignore[arg-type]
                    api_calls=draft.api_calls, is_default_export=draft.is_default,
                )
            )

    models = [m for f in by_file.values() for m in f.models]
    sql = [q for f in by_file.values() for q in f.sql]
    hooks = [h for f in by_file.values() for h in f.hooks]
    api_calls = [c for f in by_file.values() for c in f.api_calls]
    graph = [GraphEdge(source=s, target=t) for s, t in sorted(edges)]
    fingerprint = hashlib.sha256(
        "\n".join(f"{i.path}:{i.hash}" for i in sorted(files, key=lambda x: x.path)).encode()
    ).hexdigest()

    return CodeMap(
        project_id=project_id,
        root_dir=root_dir,
        fingerprint=fingerprint,
        generated_at=datetime.now(UTC),
        stats={
            "files": len(files), "routes": len(routes), "mounts": len(mounts),
            "controllers": len(controllers), "services": len(services), "models": len(models),
            "sql_queries": len(sql), "components": len(components), "hooks": len(hooks),
            "api_calls": len(api_calls), "internal_imports": len(graph),
            "external_packages": len(externals),
        },
        files=files, routes=routes, mounts=mounts, controllers=controllers, services=services,
        models=models, sql_queries=sql, components=components, hooks=hooks, api_calls=api_calls,
        dependency_graph=graph, external_packages=sorted(externals), warnings=warnings,
    )