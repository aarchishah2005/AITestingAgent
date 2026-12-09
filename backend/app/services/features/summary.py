"""Compact cluster summary for the LLM: names, paths, signatures only. Never file contents."""

import json
from collections import defaultdict
from dataclasses import dataclass

from app.models.codemap import CodeMap, ComponentInfo, MongooseModel, RouteInfo
from app.services.features.clustering import ClusteringResult

KNOWN_PACKAGES = frozenset({"react", "vite", "express", "mongoose", "mysql2", "mysql", "axios", "next", "redux", "react-router-dom"})


@dataclass
class Summary:
    text: str
    file_hashes: list[str]


def _cap(items: list[str], n: int) -> list[str]:
    return items if len(items) <= n else [*items[:n], f"+{len(items) - n} more"]


def _route(r: RouteInfo) -> str:
    out = f"{r.method} {r.full_path}"
    if r.handler:
        out += f" -> {r.handler}"
    if r.middleware:
        out += f" [{','.join(r.middleware[:3])}]"
    return out


def _model(m: MongooseModel) -> str:
    fields = ",".join(f"{f.name}{'!' if f.required else ''}" for f in m.fields[:8])
    refs = ",".join(f"{r.field}->{r.ref}" for r in m.refs[:4])
    return f"{m.name}({fields}{'; refs: ' + refs if refs else ''})"


def _component(c: ComponentInfo) -> str:
    parts = [c.name]
    if c.props:
        parts.append("props:" + ",".join(c.props[:6]))
    if c.hooks:
        parts.append("hooks:" + ",".join(c.hooks[:5]))
    if c.children:
        parts.append("renders:" + ",".join(ch.name for ch in c.children[:5]))
    return " ".join(parts[:1]) + (f"({'; '.join(parts[1:])})" if len(parts) > 1 else "")


def build_summary(cm: CodeMap, result: ClusteringResult) -> Summary:
    models, comps, hooks, ctrls, svcs, sql = (defaultdict(list) for _ in range(6))
    for m in cm.models:
        models[m.file].append(_model(m))
    for c in cm.components:
        comps[c.file].append(_component(c))
    for h in cm.hooks:
        hooks[h.file].append(h.name)
    for c in cm.controllers:
        ctrls[c.file].append(f"{c.name}:{','.join(s.name for s in c.functions[:8])}")
    for s in cm.services:
        svcs[s.file].append(f"{s.name}:{','.join(f.name for f in s.functions[:8])}")
    for q in cm.sql_queries:
        sql[q.file].append(f"{q.operation} {','.join(q.tables)}{' (dynamic)' if q.dynamic else ''}".strip())

    def gather(table: dict[str, list[str]], files: list[str], n: int) -> list[str]:
        return _cap(list(dict.fromkeys(x for f in files for x in table.get(f, []))), n)

    used: set[str] = set(result.shared_files)
    clusters_out = []
    for c in result.clusters:
        files = sorted(c.files)
        used.update(files)
        entry = {
            "id": c.key,
            "fileCount": len(files),
            "files": _cap(files, 12),
            "routes": _cap([_route(r) for r in c.routes], 15),
            "models": gather(models, files, 6),
            "controllers": gather(ctrls, files, 6),
            "services": gather(svcs, files, 6),
            "components": gather(comps, files, 10),
            "hooks": gather(hooks, files, 8),
            "sql": gather(sql, files, 6),
            "callsClusters": sorted(c.api_links),
        }
        clusters_out.append({k: v for k, v in entry.items() if v or k in ("id", "fileCount")})

    payload = {
        "packages": sorted(p for p in cm.external_packages if p in KNOWN_PACKAGES),
        "clusters": clusters_out,
        "sharedCandidates": _cap(result.shared_files, 30),
    }
    hashes = {f.path: f.hash for f in cm.files}
    return Summary(
        text=json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
        file_hashes=sorted({hashes[p] for p in used if p in hashes}),
    )