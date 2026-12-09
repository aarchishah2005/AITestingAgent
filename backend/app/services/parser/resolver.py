"""Import resolution and Express router.use mounting."""

import posixpath
from collections import defaultdict

from app.models.codemap import MountInfo, RouteInfo
from app.services.parser.extractors import FileFacts, MountDraft

_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json")
_JS_EXTS = (".js", ".jsx", ".mjs", ".cjs")

Node = tuple[str, str]  # (file, router variable)


def resolve_import(from_rel: str, source: str, known: set[str]) -> str | None:
    """Resolve a relative import to a project file (extension/index/TS-style './a.js' -> a.ts)."""
    if not source.startswith("."):
        return None
    base = posixpath.normpath(posixpath.join(posixpath.dirname(from_rel), source))
    if base == ".." or base.startswith("../"):
        return None
    candidates = [base]
    stem, ext = posixpath.splitext(base)
    if ext in _JS_EXTS:
        candidates += [stem + ".ts", stem + ".tsx"]
    candidates += [base + e for e in _EXTS]
    candidates += [posixpath.join(base, "index" + e) for e in _EXTS]
    return next((c for c in candidates if c in known), None)


def join_paths(*parts: str) -> str:
    segments: list[str] = []
    for part in parts:
        if part:
            segments.extend(s for s in part.split("/") if s)
    return "/" + "/".join(segments)


def _child_node(
    rel: str, facts: FileFacts, mount: MountDraft, by_file: dict[str, FileFacts], known: set[str]
) -> Node | None:
    if mount.target_local and mount.target_local in facts.router_vars and mount.target_local != mount.router_var:
        return (rel, mount.target_local)
    if mount.target_source:
        target = resolve_import(rel, mount.target_source, known)
        child = by_file.get(target) if target else None
        if child is not None and child.exported_router:
            return (target or "", child.exported_router)
    return None


def resolve_routes(
    by_file: dict[str, FileFacts], known: set[str]
) -> tuple[list[RouteInfo], list[MountInfo]]:
    routes_by_node: dict[Node, list[RouteInfo]] = defaultdict(list)
    for rel, facts in by_file.items():
        for route in facts.routes:
            routes_by_node[(rel, route.router)].append(route)

    edges: dict[Node, list[tuple[Node, str]]] = defaultdict(list)
    has_parent: set[Node] = set()
    mounts_out: list[MountInfo] = []
    for rel, facts in by_file.items():
        for mount in facts.mounts:
            child = _child_node(rel, facts, mount, by_file, known)
            if child is None:
                continue  # middleware or unresolved target
            parent = (rel, mount.router_var)
            edges[parent].append((child, mount.prefix))
            has_parent.add(child)
            mounts_out.append(
                MountInfo(
                    file=rel, line=mount.line, router_var=mount.router_var, prefix=mount.prefix,
                    target=mount.target_local or mount.target_source or "", target_file=child[0],
                )
            )

    all_nodes = set(routes_by_node) | set(edges) | has_parent
    out: list[RouteInfo] = []
    visited: set[Node] = set()

    def expand(node: Node, prefix: str, stack: frozenset[Node]) -> None:
        visited.add(node)
        for route in routes_by_node.get(node, []):
            out.append(route.model_copy(update={"full_path": join_paths(prefix, route.path)}))
        for child, child_prefix in edges.get(node, []):
            if child not in stack:  # cycle guard
                expand(child, join_paths(prefix, child_prefix), stack | {child})

    for root in sorted(n for n in all_nodes if n not in has_parent):
        expand(root, "", frozenset({root}))
    for node in sorted(all_nodes - visited):  # nodes only reachable through a cycle
        expand(node, "", frozenset({node}))

    out.sort(key=lambda r: (r.file, r.line, r.full_path))
    return out, mounts_out