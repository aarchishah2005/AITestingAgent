"""Select which files the Unit Test Agent writes tests for."""

import posixpath
import re
from dataclasses import dataclass

from app.agents.context import AgentContext

KIND_RANK = {"service": 0, "util": 1, "hook": 2, "controller": 3, "component": 4}
ROLE_KIND = {"service": "service", "controller": "controller", "hook": "hook", "component": "component"}
_EXCLUDE = re.compile(
    r"(\.(test|spec|stories)\.[cm]?[jt]sx?$)|(/(__tests__|__mocks__|__uml_tests__|tests?|e2e|cypress|mocks?|stories)/)"
    r"|(\.config\.[cm]?[jt]s$)|(\.d\.ts$)",
    re.I,
)
SKIP_STEMS = frozenset({"main", "index", "server"})


@dataclass(frozen=True)
class Target:
    path: str
    kind: str
    module: str
    language: str
    exports: tuple[str, ...]
    symbols: tuple[tuple[str, int], ...]  # (name, line)
    size: int
    loc: int
    hash: str


def rel_import(from_dir: str, target: str) -> str:
    stem = re.sub(r"\.[cm]?[jt]sx?$", "", target)
    rel = posixpath.relpath(stem, from_dir or ".")
    return rel if rel.startswith(".") else "./" + rel


def select_targets(ctx: AgentContext, limit: int | None = None) -> list[Target]:
    s = ctx.settings
    entries = {e for m in ctx.stack_profile.modules for e in m.entry_files}
    out: list[Target] = []
    for f in ctx.code_map.files:
        if not ctx.in_scope(f.path) or f.path in entries or f.has_syntax_errors or _EXCLUDE.search("/" + f.path):
            continue
        if posixpath.splitext(posixpath.basename(f.path))[0].lower() in SKIP_STEMS:
            continue
        kind = ROLE_KIND.get(f.role)
        if kind is None and f.role == "other" and any(x.exported and x.kind in ("function", "class") for x in f.symbols):
            kind = "util"
        if kind is None or not f.exports or f.size > s.agent_unit_max_source_bytes:
            continue
        module = ctx.module_for(f.path)
        if module is None:
            continue
        if kind in ("component", "hook") and "react" not in module.dependencies:
            continue
        out.append(
            Target(
                path=f.path, kind=kind, module=module.path, language=f.language, exports=tuple(f.exports),
                symbols=tuple((x.name, x.line) for x in f.symbols), size=f.size, loc=f.loc, hash=f.hash,
            )
        )
    out.sort(key=lambda t: (KIND_RANK[t.kind], -len(t.exports), t.path))
    return out[: limit or s.agent_unit_max_targets]