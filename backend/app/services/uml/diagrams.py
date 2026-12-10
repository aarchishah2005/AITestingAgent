"""Deterministic Mermaid generation from the CodeMap. Facts only, no LLM."""

import posixpath
import re
from collections import defaultdict

from app.models.codemap import ApiCall, CodeMap, RouteInfo
from app.models.feature import Feature
from app.models.uml import Diagram
from app.services.features.clustering import url_segments
from app.services.uml.mermaid_utils import IdMap, ident, label

MAX_FIELDS = 12
MAX_METHODS = 10
MAX_COMPONENTS = 25
MAX_ROUTE_NODES = 12
MAX_UNRESOLVED = 6
MAX_SEQUENCES = 5
MAX_QUERIES = 3

RouteIndex = list[tuple[RouteInfo, list[str]]]


# ------------------------------------------------------------------ route matching
def build_route_index(cm: CodeMap) -> RouteIndex:
    return [(r, url_segments(r.full_path)) for r in cm.routes]


def _exact(call: list[str], route: list[str]) -> bool:
    return len(call) == len(route) and all(a == b or a == "*" or b == "*" for a, b in zip(call, route))


def _suffix(call: list[str], route: list[str]) -> bool:  # axios baseURL: call '/users' vs route '/api/users'
    n = len(call)
    return 0 < n < len(route) and any(s != "*" for s in call) and all(a == b or a == "*" for a, b in zip(call, route[-n:]))


def match_routes(index: RouteIndex, call: ApiCall) -> list[RouteInfo]:
    segs = url_segments(call.url)
    if not segs:
        return []
    pool = [r for r, s in index if _exact(segs, s)] or [r for r, s in index if _suffix(segs, s)]
    return [r for r in pool if r.method in (call.method.upper(), "ALL")]


def _key(method: str, path: str, file: str, line: int) -> str:
    return f"{method} {path} {file}:{line}"


def _route_key(r: RouteInfo) -> str:
    return _key(r.method, r.full_path, r.file, r.line)


def _pretty_url(url: str) -> str:
    return re.sub(r"\{([^}]*)\}", r":\1", url)


def _stem(path: str) -> str:
    return posixpath.splitext(posixpath.basename(path))[0]


# ------------------------------------------------------------------- class diagram
def class_diagram(cm: CodeMap, feature: Feature) -> Diagram | None:
    files = set(feature.files)
    models = [m for m in cm.models if m.file in files]
    ctrls = [c for c in cm.controllers if c.file in files]
    svcs = [s for s in cm.services if s.file in files]
    tables: dict[str, set[str]] = defaultdict(set)
    table_files: dict[str, set[str]] = defaultdict(set)
    for q in cm.sql_queries:
        if q.file in files:
            for t in q.tables:
                tables[t].add(q.operation)
                table_files[t].add(q.file)
    if not (models or ctrls or svcs or tables):
        return None

    ids = IdMap()
    lines = ["classDiagram"]
    edges: list[str] = []
    seen: set[tuple[str, str, str, str]] = set()
    declared: set[str] = set()
    file_ids: dict[str, list[str]] = defaultdict(list)

    def declare(cid: str, annotation: str, members: list[str]) -> None:
        if cid in declared:
            return
        declared.add(cid)
        lines.append(f"  class {cid} {{")
        lines.append(f"    <<{annotation}>>")
        lines.extend(f"    {m}" for m in members)
        lines.append("  }")

    def link(a: str, arrow: str, b: str, text: str) -> None:
        k = (a, arrow, b, text)
        if k not in seen:
            seen.add(k)
            edges.append(f"  {a} {arrow} {b} : {text}")

    model_ids: dict[str, str] = {}
    for m in models:
        cid = ids.get(f"model:{m.name}", m.name)
        model_ids[m.name] = cid
        file_ids[m.file].append(cid)
        members = [
            f"+{'List~' + ident(f.type) + '~' if f.is_array else ident(f.type)} {ident(f.name)}"
            for f in m.fields[:MAX_FIELDS]
        ]
        declare(cid, "Model", members)

    all_models = {m.name for m in cm.models}
    for m in models:
        for ref in m.refs:
            if ref.ref not in all_models:
                continue
            if ref.ref not in model_ids:  # referenced model from another feature: stub class
                tid = ids.get(f"model:{ref.ref}", ref.ref)
                model_ids[ref.ref] = tid
                declare(tid, "Model", [])
            fld = next((f for f in m.fields if f.name == ref.field), None)
            arrow = '--> "*"' if fld is not None and fld.is_array else "-->"
            link(model_ids[m.name], arrow, model_ids[ref.ref], ident(ref.field))

    for kind, items in (("Controller", ctrls), ("Service", svcs)):
        for unit in items:
            cid = ids.get(f"{kind}:{unit.file}", unit.name)
            file_ids[unit.file].append(cid)
            declare(cid, kind, [f"+{ident(f.name)}()" for f in unit.functions[:MAX_METHODS]])

    for t in sorted(tables):
        tid = ids.get(f"table:{t}", t)
        declare(tid, "Table", [f"+{op}()" for op in sorted(tables[t])])
        for f in sorted(table_files[t]):
            for src in file_ids.get(f, [])[:1]:
                link(src, "..>", tid, "SQL")

    for e in cm.dependency_graph:
        if e.source != e.target and e.source in file_ids and e.target in file_ids:
            link(file_ids[e.source][0], "..>", file_ids[e.target][0], "uses")

    return Diagram(id="class", title="Class diagram", type="class", mermaid="\n".join([*lines, *edges]))


# --------------------------------------------------------------- component diagram
def component_diagram(cm: CodeMap, feature: Feature, index: RouteIndex | None = None) -> Diagram | None:
    index = index if index is not None else build_route_index(cm)
    files = set(feature.files)
    comps = [c for c in cm.components if c.file in files][:MAX_COMPONENTS]
    hooks = [h for h in cm.hooks if h.file in files]
    if not comps and not hooks:
        return None

    ids = IdMap()
    ui: list[str] = []
    edges: list[str] = []
    seen: set[tuple[str, str, str, str]] = set()
    comp_id: dict[tuple[str, str], str] = {}
    by_name: dict[str, list[str]] = defaultdict(list)
    for c in comps:
        cid = ids.get(f"c:{c.file}:{c.name}", f"C_{c.name}")
        comp_id[(c.file, c.name)] = cid
        by_name[c.name].append(cid)
        ui.append(f'    {cid}["{label(c.name)}"]')
    hook_id: dict[str, str] = {}
    for h in hooks:
        hid = ids.get(f"h:{h.file}:{h.name}", f"H_{h.name}")
        hook_id[h.name] = hid
        ui.append(f'    {hid}(["{label(h.name)}"])')

    def edge(a: str, arrow: str, b: str, text: str = "") -> None:
        k = (a, arrow, b, text)
        if k not in seen:
            seen.add(k)
            edges.append(f"  {a} {arrow}{'|' + text + '|' if text else ''} {b}")

    api_nodes: list[str] = []
    route_node: dict[str, str] = {}
    unresolved: list[str] = []
    unres_node: dict[str, str] = {}

    def call_edges(owner: str, calls: list[ApiCall]) -> None:
        for call in calls:
            matched = match_routes(index, call)
            if matched:
                for r in matched[:2]:
                    key = _route_key(r)
                    if key not in route_node:
                        if len(route_node) >= MAX_ROUTE_NODES:
                            continue
                        rid = ids.get(f"r:{key}", f"R_{r.method}_{r.full_path}")
                        route_node[key] = rid
                        text = label(f"{r.method} {r.full_path}")
                        api_nodes.append(f'    {rid}{{{{"{text}"}}}}')
                    edge(owner, "-->", route_node[key], "HTTP")
            else:
                text = f"{call.method} {_pretty_url(call.url)}"
                if text not in unres_node:
                    if len(unres_node) >= MAX_UNRESOLVED:
                        continue
                    xid = ids.get(f"x:{text}", f"X_{len(unres_node) + 1}")
                    unres_node[text] = xid
                    unresolved.append(f'    {xid}["{label(text)}"]')
                edge(owner, "-.->", unres_node[text], "HTTP")

    for c in comps:
        src = comp_id[(c.file, c.name)]
        for ch in c.children:
            tgt = comp_id.get((ch.file or "", ch.name))
            if tgt is None and len(by_name.get(ch.name, [])) == 1:
                tgt = by_name[ch.name][0]
            if tgt and tgt != src:
                edge(src, "-->", tgt)
        for hk in c.hooks:
            if hk in hook_id:
                edge(src, "-->", hook_id[hk], "uses")
        call_edges(src, c.api_calls)
    for h in hooks:
        call_edges(hook_id[h.name], h.api_calls)

    out = ["flowchart LR", '  subgraph UI["React UI"]', *ui, "  end"]
    if api_nodes:
        out += ['  subgraph API["Backend routes"]', *api_nodes, "  end"]
    if unresolved:
        out += ['  subgraph EXT["Unresolved calls"]', *unresolved, "  end"]
    notes = ["Dotted arrows are API calls that match no route found in the project."] if unresolved else []
    return Diagram(
        id="components", title="Component diagram", type="flowchart", mermaid="\n".join([*out, *edges]), notes=notes
    )


# -------------------------------------------------------------- sequence diagrams
def _find_handler_file(
    handler: str | None, files: set[str], info: dict, route_file: str
) -> tuple[str | None, str | None]:
    if not handler or handler == "<inline>":
        return None, None
    tokens = re.findall(r"[A-Za-z_$][\w$]*", handler)
    if not tokens:
        return None, None
    fn = tokens[-1]
    cands = sorted(
        (p for p in files if p in info and any(s.name == fn or s.name.endswith(f".{fn}") for s in info[p].symbols)),
        key=lambda p: (info[p].role != "controller", p == route_file, p),
    )
    return (cands[0] if cands else None), fn


def sequence_diagrams(
    cm: CodeMap, feature: Feature, index: RouteIndex | None = None, limit: int = MAX_SEQUENCES
) -> list[Diagram]:
    index = index if index is not None else build_route_index(cm)
    files = set(feature.files)
    info = {f.path: f for f in cm.files}
    route_info = {_route_key(r): r for r in cm.routes}
    models_by_file: dict[str, list[str]] = defaultdict(list)
    for m in cm.models:
        models_by_file[m.file].append(m.name)
    sql_by_file: dict = defaultdict(list)
    for q in cm.sql_queries:
        sql_by_file[q.file].append(q)

    callers: dict[str, str] = {}
    owners = [(c.name, c.api_calls) for c in cm.components] + [(h.name, h.api_calls) for h in cm.hooks]
    for owner, calls in owners:
        for call in calls:
            for r in match_routes(index, call):
                callers.setdefault(_route_key(r), owner)
    db_name = "MySQL" if {"mysql2", "mysql"} & set(cm.external_packages) else "SQL database"

    built: list[tuple[int, int, Diagram]] = []
    for pos, r in enumerate(feature.routes):
        key = _key(r.method, r.path, r.file, r.line)
        ri = route_info.get(key)
        middleware = ri.middleware if ri else []
        handler_file, fn = _find_handler_file(r.handler, files, info, r.file)
        ctrl_file = handler_file if handler_file and handler_file != r.file else None
        base_path = handler_file or r.file
        base = info.get(base_path)

        services: list[str] = []
        if base:
            for imp in base.imports:
                t = imp.resolved
                if t and t in files and t != base_path and t in info and info[t].role == "service" and t not in services:
                    services.append(t)
        model_names: list[str] = []
        for p in [base_path, *services]:
            if p in info:
                for imp in info[p].imports:
                    t = imp.resolved
                    if t and t in files and t in info and info[t].role == "model":
                        model_names += [n for n in models_by_file[t] if n not in model_names]

        decls: list[str] = []
        ids: dict[str, str] = {}

        def part(k: str, kind: str, text: str) -> str:
            if k not in ids:
                pid = f"p{len(ids)}"
                ids[k] = pid
                decls.append(f"  {kind} {pid} as {label(text, 40)}")
            return ids[k]

        client = part("client", "actor", callers.get(key, "Client"))
        api = part("api", "participant", _stem(r.file))
        body = [f"  {client}->>{api}: {label(f'{r.method} {r.path}', 70)}"]
        if middleware:
            body.append(f"  Note over {api}: {label('middleware: ' + ', '.join(middleware), 70)}")
        cur = api
        if ctrl_file:
            cur = part("ctrl", "participant", _stem(ctrl_file))
            body.append(f"  {api}->>{cur}: {label(fn or 'handle')}()")

        def sql_steps(src: str, file_path: str) -> None:
            for q in sql_by_file.get(file_path, [])[:MAX_QUERIES]:
                d = part("db", "participant", db_name)
                body.append(f"  {src}->>{d}: {label(q.operation + ' ' + ', '.join(q.tables), 50)}")
                body.append(f"  {d}-->>{src}: result")

        for t in services:
            sv = part(f"svc:{t}", "participant", _stem(t))
            body.append(f"  {cur}->>{sv}: calls service logic")
            sql_steps(sv, t)
            body.append(f"  {sv}-->>{cur}: data")
        sql_steps(cur, base_path)
        if model_names:
            mg = part("mongo", "participant", "MongoDB")
            for n in model_names[:3]:
                body.append(f"  {cur}->>{mg}: {label(n + ' model')}")
            body.append(f"  {mg}-->>{cur}: documents")
        if cur != api:
            body.append(f"  {cur}-->>{api}: result")
        body.append(f"  {api}-->>{client}: response")

        built.append(
            (
                -len(body),
                pos,
                Diagram(
                    id="", title=f"Sequence: {r.method} {r.path}", type="sequence",
                    mermaid="\n".join(["sequenceDiagram", "  autonumber", *decls, *body]),
                ),
            )
        )

    built.sort(key=lambda x: (x[0], x[1]))
    out: list[Diagram] = []
    for n, (_, _, d) in enumerate(built[:limit], start=1):
        out.append(d.model_copy(update={"id": f"sequence-{n}"}))
    return out