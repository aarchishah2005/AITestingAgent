"""Per-file fact extraction (JS/JSX/TS/TSX) with tree-sitter. Facts only, no LLM."""

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from tree_sitter import Node

from app.models.codemap import (
    ApiCall,
    FileInfo,
    HookInfo,
    ImportInfo,
    ModelField,
    ModelRef,
    MongooseModel,
    RouteInfo,
    SqlQuery,
    SymbolInfo,
)
from app.services.parser.schema_fields import parse_schema_fields
from app.services.parser.ts_utils import (
    FUNCTION_TYPES,
    call_args,
    compact,
    end_line,
    enclosing_function,
    field_text,
    flatten_handlers,
    get_parser,
    grammar_for,
    has_substitution,
    label,
    line,
    object_pairs,
    string_value,
    text,
    unwrap,
    unwrap_function,
    walk,
)

HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
ROUTE_METHODS = HTTP_METHODS | {"all"}
ROUTER_FALLBACK = frozenset({"app", "router"})
API_CLIENT_NAMES = frozenset({"api", "apiclient", "http", "client", "instance"})
JSX_TYPES = frozenset({"jsx_element", "jsx_self_closing_element", "jsx_fragment"})
HOOK_RE = re.compile(r"^use[A-Z0-9]")
SQL_RE = re.compile(
    r"^\s*(select|insert|update|delete|create|alter|drop|replace|with|show|truncate)\b", re.I
)
TABLE_RE = re.compile(
    r"(?<!for\s)(?<!key\s)\b(?:from|join|into|update|table)\s+"
    r"(?:if\s+(?:not\s+)?exists\s+)?`?([A-Za-z_][\w.]*)`?",
    re.I,
)
TEMPLATE_SUBST_RE = re.compile(r"\$\{\s*([^}]*?)\s*\}")
LANG_BY_EXT = {
    ".js": "js", ".mjs": "js", ".cjs": "js", ".jsx": "jsx",
    ".ts": "ts", ".mts": "ts", ".cts": "ts", ".tsx": "tsx",
}


@dataclass
class MountDraft:
    file: str
    line: int
    router_var: str
    prefix: str
    target_local: str | None
    target_source: str | None


@dataclass
class ComponentDraft:
    name: str
    file: str
    line: int
    end_line: int
    kind: str
    props: list[str]
    hooks: list[str]
    children: list[str]
    is_default: bool
    api_calls: list[ApiCall] = field(default_factory=list)


@dataclass
class FileFacts:
    info: FileInfo
    routes: list[RouteInfo]
    mounts: list[MountDraft]
    router_vars: dict[str, str]
    exported_router: str | None
    models: list[MongooseModel]
    sql: list[SqlQuery]
    api_calls: list[ApiCall]
    components: list[ComponentDraft]
    hooks: list[HookInfo]
    bindings: dict[str, str]  # local identifier -> import/require source


# ---------------------------------------------------------------- small helpers
def pattern_entries(pattern: Node) -> list[tuple[str, str]]:
    """(key, local name) pairs of an object destructuring pattern."""
    out: list[tuple[str, str]] = []
    for child in pattern.named_children:
        if child.type == "shorthand_property_identifier_pattern":
            out.append((text(child), text(child)))
        elif child.type == "object_assignment_pattern":
            left = child.child_by_field_name("left")
            if left is not None:
                out.append((text(left), text(left)))
        elif child.type == "pair_pattern":
            key = child.child_by_field_name("key")
            value = child.child_by_field_name("value")
            if key is None:
                continue
            name = string_value(key) if key.type == "string" else text(key)
            if value is not None and value.type == "assignment_pattern":
                value = value.child_by_field_name("left")
            local = text(value) if value is not None and value.type == "identifier" else name
            out.append((name or "", local or name or ""))
    return [(k, v) for k, v in out if k]


def require_source(node: Node | None) -> str | None:
    """'./x' for require('./x'), require('./x').y, require('express').Router()."""
    n = unwrap(node)
    while n is not None:
        if n.type == "call_expression":
            fn = n.child_by_field_name("function")
            if fn is not None and fn.type == "identifier" and text(fn) == "require":
                args = call_args(n)
                return string_value(args[0]) if args else None
            if fn is not None and fn.type == "member_expression":
                n = unwrap(fn.child_by_field_name("object"))
                continue
            return None
        if n.type == "member_expression":
            n = unwrap(n.child_by_field_name("object"))
            continue
        return None
    return None


def has_jsx(node: Node) -> bool:
    return any(n.type in JSX_TYPES for n in walk(node))


def collect_hooks(node: Node) -> list[str]:
    out: list[str] = []
    for n in walk(node):
        if n.type != "call_expression":
            continue
        fn = n.child_by_field_name("function")
        if fn is None:
            continue
        name: str | None = None
        if fn.type == "identifier":
            name = text(fn)
        elif fn.type == "member_expression":
            obj, prop = fn.child_by_field_name("object"), fn.child_by_field_name("property")
            if obj is not None and prop is not None and text(obj) == "React":
                name = text(prop)
        if name and HOOK_RE.match(name) and name not in out:
            out.append(name)
    return out


def collect_children(node: Node) -> list[str]:
    out: list[str] = []
    for n in walk(node):
        if n.type in ("jsx_opening_element", "jsx_self_closing_element"):
            name_node = n.child_by_field_name("name")
            if name_node is None:
                continue
            name = compact(text(name_node))
            if name[:1].isupper() and name not in ("Fragment", "React.Fragment") and name not in out:
                out.append(name)
    return out


def collect_props(fn: Node) -> list[str]:
    params = fn.child_by_field_name("parameters")
    if params is None:
        params = fn.child_by_field_name("parameter")
    first: Node | None = None
    if params is not None:
        if params.type == "formal_parameters":
            first = next((c for c in params.named_children if c.type != "comment"), None)
        else:
            first = params
    if first is None:
        return []
    if first.type in ("required_parameter", "optional_parameter"):
        inner = first.child_by_field_name("pattern")
        if inner is not None:
            first = inner
    if first.type == "assignment_pattern":
        left = first.child_by_field_name("left")
        if left is not None:
            first = left
    if first.type == "object_pattern":
        return [key for key, _ in pattern_entries(first)]
    if first.type == "identifier":
        pname = text(first)
        body = fn.child_by_field_name("body")
        out: list[str] = []
        if body is None:
            return out
        for n in walk(body):
            if n.type == "member_expression":
                obj, prop = n.child_by_field_name("object"), n.child_by_field_name("property")
                if (
                    obj is not None
                    and prop is not None
                    and obj.type == "identifier"
                    and text(obj) == pname
                    and text(prop) not in out
                ):
                    out.append(text(prop))
            elif n.type == "variable_declarator":
                nm, val = n.child_by_field_name("name"), n.child_by_field_name("value")
                if nm is not None and nm.type == "object_pattern" and val is not None and text(val) == pname:
                    for key, _ in pattern_entries(nm):
                        if key not in out:
                            out.append(key)
        return out
    return []


def _url_text(node: Node) -> tuple[str, bool]:
    n = unwrap(node)
    if n is not None and n.type in ("string", "template_string"):
        return TEMPLATE_SUBST_RE.sub(r"{\1}", string_value(n) or ""), True
    return compact(text(n))[:120], False


def _flatten_concat(node: Node | None) -> tuple[str, bool] | None:
    """Literal text of a string / template / 'a' + b concatenation, plus a 'dynamic' flag."""
    n = unwrap(node)
    if n is None:
        return None
    if n.type == "string":
        return string_value(n) or "", False
    if n.type == "template_string":
        return string_value(n) or "", has_substitution(n)
    if n.type == "binary_expression" and compact(field_text(n, "operator") or "") == "+":
        left = _flatten_concat(n.child_by_field_name("left"))
        right = _flatten_concat(n.child_by_field_name("right"))
        if left is None and right is None:
            return None
        return (
            (left[0] if left else "${?}") + (right[0] if right else "${?}"),
            True if (left is None or right is None) else (left[1] or right[1]),
        )
    return None


def _sql_text(node: Node) -> tuple[str, bool] | None:
    n = unwrap(node)
    if n is not None and n.type == "object":
        sql_node = object_pairs(n).get("sql")
        return _flatten_concat(sql_node) if sql_node is not None else None
    return _flatten_concat(n)


def _declared_name(node: Node) -> str | None:
    parent = node.parent
    while parent is not None and parent.type in ("parenthesized_expression", "as_expression", "satisfies_expression"):
        parent = parent.parent
    if parent is None:
        return None
    if parent.type == "variable_declarator":
        nm = parent.child_by_field_name("name")
        return text(nm) if nm is not None and nm.type == "identifier" else None
    if parent.type == "assignment_expression":
        left = parent.child_by_field_name("left")
        return text(left) if left is not None and left.type == "identifier" else None
    return None


def _receiver_name(obj: Node | None) -> str | None:
    n = unwrap(obj)
    return text(n) if n is not None and n.type == "identifier" else None


def _route_chain(obj: Node | None) -> tuple[str | None, str] | None:
    """router.route('/x').get(h).post(h): walk back to the .route() call."""
    n = unwrap(obj)
    while n is not None and n.type == "call_expression":
        fn = n.child_by_field_name("function")
        if fn is None or fn.type != "member_expression":
            return None
        prop = text(fn.child_by_field_name("property"))
        if prop == "route":
            args = call_args(n)
            if not args:
                return None
            path_node = unwrap(args[0])
            path = string_value(path_node) if path_node is not None and path_node.type in ("string", "template_string") else label(path_node)
            return _receiver_name(fn.child_by_field_name("object")), path or ""
        if prop in ROUTE_METHODS:
            n = unwrap(fn.child_by_field_name("object"))
            continue
        return None
    return None


# ------------------------------------------------------------------- extractor
class _Extractor:
    def __init__(self, rel: str, source: bytes, sha: str, ext: str) -> None:
        self.rel, self.source, self.sha, self.ext = rel, source, sha, ext
        self.imports: list[ImportInfo] = []
        self.bindings: dict[str, str] = {}
        self.router_vars: dict[str, str] = {}
        self.route_cands: list[tuple[str, RouteInfo]] = []
        self.mounts: list[MountDraft] = []
        self.symbols: dict[str, SymbolInfo] = {}
        self.exported: set[str] = set()
        self.export_default: str | None = None
        self.has_default_export = False
        self.schemas: dict[str, list[ModelField]] = {}
        self.model_drafts: list[tuple[str, str | None, list[ModelField] | None, int]] = []
        self.sql: list[SqlQuery] = []
        self.direct_calls: list[ApiCall] = []
        self.api_cands: list[tuple[str, ApiCall, bool]] = []
        self.axios_instances: set[str] = set()
        self.comp_drafts: list[ComponentDraft] = []
        self.hook_drafts: list[tuple[str, int, int, list[str]]] = []

    # ---- driver
    def run(self) -> FileFacts:
        tree = get_parser(grammar_for(self.ext)).parse(self.source)
        root = tree.root_node
        for stmt in root.named_children:
            if stmt.type == "export_statement":
                self._export(stmt)
            else:
                self._declaration(stmt, exported=False, default=False)
        for node in walk(root):
            t = node.type
            if t == "import_statement":
                self._import(node)
            elif t == "call_expression":
                self._call(node)
            elif t == "new_expression":
                self._new(node)
            elif t == "variable_declarator":
                self._declarator(node)
            elif t == "assignment_expression":
                self._assign(node)
        return self._finish(root.has_error)

    # ---- symbols / components / hooks
    def _symbol(self, name: str, kind: str, ln: int, exported: bool) -> None:
        if name in self.symbols:
            if exported:
                self.symbols[name].exported = True
        else:
            self.symbols[name] = SymbolInfo(name=name, kind=kind, line=ln, exported=exported)  # type: ignore[arg-type]
        if exported:
            self.exported.add(name)

    def _candidate(self, name: str, fn: Node, span: Node, default: bool) -> None:
        if HOOK_RE.match(name):
            self.hook_drafts.append((name, line(span), end_line(span), collect_hooks(fn)))
        elif name[:1].isupper() and has_jsx(fn):
            self.comp_drafts.append(
                ComponentDraft(
                    name=name, file=self.rel, line=line(span), end_line=end_line(span), kind="function",
                    props=collect_props(fn), hooks=collect_hooks(fn), children=collect_children(fn),
                    is_default=default,
                )
            )

    def _class_component(self, name: str, node: Node, default: bool) -> None:
        heritage = next((c for c in node.children if c.type == "class_heritage"), None)
        if heritage is None or not re.search(r"\b(?:React\.)?(?:Pure)?Component\b", text(heritage)):
            return
        if not has_jsx(node):
            return
        props: list[str] = []
        for n in walk(node):
            if n.type == "member_expression":
                obj, prop = n.child_by_field_name("object"), n.child_by_field_name("property")
                if obj is not None and prop is not None and compact(text(obj)) == "this.props" and text(prop) not in props:
                    props.append(text(prop))
        self.comp_drafts.append(
            ComponentDraft(
                name=name, file=self.rel, line=line(node), end_line=end_line(node), kind="class",
                props=props, hooks=[], children=collect_children(node), is_default=default,
            )
        )

    def _declaration(self, node: Node, exported: bool, default: bool) -> None:
        t = node.type
        if t in ("function_declaration", "generator_function_declaration"):
            name = field_text(node, "name")
            if name:
                self._symbol(name, "function", line(node), exported)
                self._candidate(name, node, node, default)
            elif default:
                stem = PurePosixPath(self.rel).stem
                if stem[:1].isupper():
                    self._candidate(stem, node, node, True)
        elif t in ("class_declaration", "abstract_class_declaration"):
            name = field_text(node, "name")
            if not name:
                return
            self._symbol(name, "class", line(node), exported)
            body = node.child_by_field_name("body")
            if body is not None:
                for member in body.named_children:
                    if member.type == "method_definition":
                        mname = field_text(member, "name")
                        if mname and mname != "constructor":
                            self._symbol(f"{name}.{mname}", "method", line(member), exported)
            self._class_component(name, node, default)
        elif t in ("lexical_declaration", "variable_declaration"):
            for decl in node.named_children:
                if decl.type != "variable_declarator":
                    continue
                nm, val = decl.child_by_field_name("name"), decl.child_by_field_name("value")
                if nm is None or nm.type != "identifier":
                    continue
                fn = unwrap_function(val)
                self._symbol(text(nm), "function" if fn is not None else "const", line(decl), exported)
                if fn is not None:
                    self._candidate(text(nm), fn, decl, default)

    def _export(self, stmt: Node) -> None:
        decl = stmt.child_by_field_name("declaration")
        value = stmt.child_by_field_name("value")
        source = stmt.child_by_field_name("source")
        is_default = any(c.type == "default" for c in stmt.children)
        if is_default:
            self.has_default_export = True
        if decl is not None:
            self._declaration(decl, exported=True, default=is_default)
            if is_default:
                name = field_text(decl, "name")
                if name:
                    self.export_default = name
            return
        if value is not None:
            v = unwrap(value)
            if v is not None and v.type == "identifier":
                self.export_default = text(v)
                self.exported.add(text(v))
            elif v is not None:
                fn = unwrap_function(v)
                stem = PurePosixPath(self.rel).stem
                if fn is not None and stem[:1].isupper():
                    self._candidate(stem, fn, v, True)
            return
        names: list[str] = []
        for child in stmt.named_children:
            if child.type == "export_clause":
                for spec in child.named_children:
                    if spec.type != "export_specifier":
                        continue
                    nm = field_text(spec, "name") or ""
                    alias = field_text(spec, "alias")
                    names.append(nm)
                    if source is None:
                        self.exported.add(nm)
                        if alias == "default":
                            self.export_default = nm
                            self.has_default_export = True
        if source is not None:
            src = string_value(source)
            if src:
                self.imports.append(ImportInfo(source=src, names=names or ["*"], kind="reexport"))

    # ---- visitors
    def _import(self, node: Node) -> None:
        src = string_value(node.child_by_field_name("source"))
        if src is None:
            return
        names: list[str] = []
        clause = next((c for c in node.named_children if c.type == "import_clause"), None)
        if clause is not None:
            for child in clause.named_children:
                if child.type == "identifier":
                    names.append("default")
                    self.bindings[text(child)] = src
                elif child.type == "named_imports":
                    for spec in child.named_children:
                        if spec.type != "import_specifier":
                            continue
                        nm = field_text(spec, "name") or ""
                        alias = field_text(spec, "alias")
                        names.append(nm)
                        self.bindings[alias or nm] = src
                elif child.type == "namespace_import":
                    ident = next((x for x in child.named_children if x.type == "identifier"), None)
                    names.append("*")
                    if ident is not None:
                        self.bindings[text(ident)] = src
        self.imports.append(ImportInfo(source=src, names=names, kind="esm"))

    def _declarator(self, node: Node) -> None:
        nm, val = node.child_by_field_name("name"), node.child_by_field_name("value")
        if nm is None or val is None:
            return
        v = unwrap(val)
        src = require_source(v)
        if src is not None:
            if nm.type == "identifier":
                self.bindings[text(nm)] = src
            elif nm.type == "object_pattern":
                for _, local in pattern_entries(nm):
                    self.bindings[local] = src
        if nm.type != "identifier" or v is None or v.type != "call_expression":
            return
        name = text(nm)
        callee = compact(text(v.child_by_field_name("function")))
        if callee == "express":
            self.router_vars[name] = "app"
        elif callee == "Router" or callee.endswith(".Router"):
            self.router_vars[name] = "router"
        elif callee == "axios.create":
            self.axios_instances.add(name)

    def _assign(self, node: Node) -> None:
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        if left is None or right is None or left.type != "member_expression":
            return
        lt, r = compact(text(left)), unwrap(right)
        if r is None:
            return
        if lt == "module.exports":
            self.has_default_export = True
            if r.type == "identifier":
                self.export_default = text(r)
                self.exported.add(text(r))
            elif r.type == "object":
                for child in r.named_children:
                    if child.type == "shorthand_property_identifier":
                        self.exported.add(text(child))
                    elif child.type == "pair":
                        key = child.child_by_field_name("key")
                        val = unwrap(child.child_by_field_name("value"))
                        key_text = text(key) if key is not None else ""
                        if val is not None and val.type == "identifier":
                            self.exported.add(text(val))
                        elif key_text:
                            is_fn = unwrap_function(val) is not None
                            self._symbol(key_text, "function" if is_fn else "const", line(child), True)
                    elif child.type == "method_definition":
                        mname = field_text(child, "name")
                        if mname:
                            self._symbol(mname, "function", line(child), True)
            return
        parts = lt.split(".")
        if (parts[0] == "exports" and len(parts) == 2) or (lt.startswith("module.exports.") and len(parts) == 3):
            is_fn = unwrap_function(r) is not None
            self._symbol(parts[-1], "function" if is_fn else "const", line(node), True)

    def _new(self, node: Node) -> None:
        ctor = compact(text(node.child_by_field_name("constructor")))
        if ctor not in ("Schema", "mongoose.Schema"):
            return
        args = call_args(node)
        first = unwrap(args[0]) if args else None
        if first is not None and first.type == "object":
            var = _declared_name(node)
            if var:
                self.schemas[var] = parse_schema_fields(first)

    def _call(self, node: Node) -> None:
        fn = node.child_by_field_name("function")
        if fn is None:
            return
        args = call_args(node)
        if fn.type == "identifier":
            name = text(fn)
            if name == "require":
                src = string_value(args[0]) if args else None
                if src:
                    self.imports.append(ImportInfo(source=src, kind="cjs"))
            elif name == "fetch":
                self._fetch(node, args)
            elif name == "axios":
                self._axios_config(node, args)
            elif name == "model":
                self._model_call(node, args)
            return
        if fn.type == "import":
            src = string_value(args[0]) if args else None
            if src:
                self.imports.append(ImportInfo(source=src, kind="dynamic"))
            return
        if fn.type != "member_expression":
            return
        obj, prop_node = fn.child_by_field_name("object"), fn.child_by_field_name("property")
        if obj is None or prop_node is None:
            return
        prop, ln = text(prop_node), line(prop_node)
        if prop == "model" and compact(text(obj)) == "mongoose":
            self._model_call(node, args)
        if prop == "use" or prop in ROUTE_METHODS:
            self._route_or_use(obj, prop, ln, args)
        if prop in HTTP_METHODS:
            self._http_client(node, obj, prop, ln, args)
        if prop in ("query", "execute"):
            self._sql(node, obj, ln, args)

    def _route_or_use(self, obj: Node, prop: str, ln: int, args: list[Node]) -> None:
        if prop == "use":
            recv = _receiver_name(obj)
            if recv is None:
                return
            prefix, rest = "", args
            first = unwrap(args[0]) if args else None
            if first is not None and first.type in ("string", "template_string"):
                prefix, rest = string_value(first) or "", args[1:]
            elif first is not None and first.type == "array":
                strings = [string_value(c) for c in first.named_children if c.type == "string"]
                prefix, rest = (strings[0] or "") if strings else "", args[1:]
            for arg in rest:
                a = unwrap(arg)
                if a is None:
                    continue
                if a.type in ("identifier", "member_expression"):
                    self.mounts.append(MountDraft(self.rel, ln, recv, prefix, compact(text(a)), None))
                elif a.type == "call_expression":
                    fn = a.child_by_field_name("function")
                    if fn is not None and fn.type == "identifier" and text(fn) == "require":
                        src = require_source(a)
                        if src:
                            self.mounts.append(MountDraft(self.rel, ln, recv, prefix, None, src))
            return

        chain = _route_chain(obj)
        if chain is not None:
            recv, path = chain
            handler_nodes = args
        else:
            recv = _receiver_name(obj)
            if recv is None or len(args) < 2:  # app.get('setting') is not a route
                return
            path_node = unwrap(args[0])
            path = (
                string_value(path_node)
                if path_node is not None and path_node.type in ("string", "template_string")
                else label(path_node)
            ) or ""
            handler_nodes = args[1:]
        if recv is None:
            return
        labels = [label(h) for h in flatten_handlers(handler_nodes)]
        if not labels:
            return
        route = RouteInfo(
            method=prop.upper(), path=path, full_path=path, handler=labels[-1],
            middleware=labels[:-1], file=self.rel, line=ln, router=recv,
        )
        self.route_cands.append((recv, route))

    def _http_client(self, node: Node, obj: Node, prop: str, ln: int, args: list[Node]) -> None:
        recv = _receiver_name(obj)
        if recv is None or not args:
            return
        url, is_str = _url_text(args[0])
        call = ApiCall(
            client=recv, method=prop.upper(), url=url, file=self.rel, line=ln,
            function=enclosing_function(node),
        )
        self.api_cands.append((recv, call, is_str))

    def _fetch(self, node: Node, args: list[Node]) -> None:
        if not args:
            return
        url, _ = _url_text(args[0])
        method = "GET"
        if len(args) > 1:
            opts = unwrap(args[1])
            if opts is not None and opts.type == "object":
                m = string_value(object_pairs(opts).get("method"))
                if m:
                    method = m.upper()
        self.direct_calls.append(
            ApiCall(client="fetch", method=method, url=url, file=self.rel, line=line(node), function=enclosing_function(node))
        )

    def _axios_config(self, node: Node, args: list[Node]) -> None:
        cfg = unwrap(args[0]) if args else None
        if cfg is None or cfg.type != "object":
            return
        pairs = object_pairs(cfg)
        if "url" not in pairs:
            return
        url, _ = _url_text(pairs["url"])
        method = (string_value(pairs.get("method")) or "GET").upper()
        self.direct_calls.append(
            ApiCall(client="axios", method=method, url=url, file=self.rel, line=line(node), function=enclosing_function(node))
        )

    def _sql(self, node: Node, obj: Node, ln: int, args: list[Node]) -> None:
        if not args:
            return
        res = _sql_text(args[0])
        if res is None:
            return
        sql, dynamic = res
        match = SQL_RE.match(sql)
        if match is None:
            return
        tables = list(dict.fromkeys(t.strip("`") for t in TABLE_RE.findall(sql)))
        self.sql.append(
            SqlQuery(
                file=self.rel, line=ln, operation=match.group(1).upper(), tables=tables,
                sql=compact(sql)[:300], dynamic=dynamic, client=compact(text(obj))[:60],
                function=enclosing_function(node),
            )
        )

    def _model_call(self, node: Node, args: list[Node]) -> None:
        if len(args) < 2:  # mongoose.model('X') is a lookup, not a definition
            return
        name = string_value(args[0])
        if not name:
            return
        schema_arg = unwrap(args[1])
        var: str | None = None
        inline: list[ModelField] | None = None
        if schema_arg is not None and schema_arg.type == "identifier":
            var = text(schema_arg)
        elif schema_arg is not None and schema_arg.type == "new_expression":
            inner = call_args(schema_arg)
            first = unwrap(inner[0]) if inner else None
            if first is not None and first.type == "object":
                inline = parse_schema_fields(first)
        self.model_drafts.append((name, var, inline, line(node)))

    # ---- assemble
    def _finish(self, has_errors: bool) -> FileFacts:
        seen: set[tuple[str, str]] = set()
        imports: list[ImportInfo] = []
        for imp in self.imports:
            if (imp.source, imp.kind) not in seen:
                seen.add((imp.source, imp.kind))
                imports.append(imp)

        routes: list[RouteInfo] = []
        for recv, route in self.route_cands:
            if recv in self.router_vars or recv in ROUTER_FALLBACK:
                self.router_vars.setdefault(recv, "router")
                routes.append(route)
        mounts: list[MountDraft] = []
        for m in self.mounts:
            if m.router_var in self.router_vars or m.router_var in ROUTER_FALLBACK:
                self.router_vars.setdefault(m.router_var, "router")
                if m.target_source is None and m.target_local:
                    m.target_source = self.bindings.get(m.target_local) or self.bindings.get(m.target_local.split(".")[0])
                mounts.append(m)

        exported_router: str | None = None
        if self.export_default in self.router_vars:
            exported_router = self.export_default
        else:
            only = [v for v, kind in self.router_vars.items() if kind == "router"]
            if len(only) == 1 and routes:
                exported_router = only[0]

        calls = list(self.direct_calls)
        for recv, call, is_str in self.api_cands:
            if recv in self.router_vars:
                continue
            if recv == "axios" or recv in self.axios_instances:
                calls.append(call)
            elif recv.lower() in API_CLIENT_NAMES and is_str and call.url.startswith(("/", "http")):
                calls.append(call)
        calls.sort(key=lambda c: c.line)

        for comp in self.comp_drafts:
            comp.api_calls = [c for c in calls if comp.line <= c.line <= comp.end_line]
            comp.is_default = comp.is_default or comp.name == self.export_default
        hooks = [
            HookInfo(
                name=name, file=self.rel, line=start, hooks_used=used,
                api_calls=[c for c in calls if start <= c.line <= stop],
            )
            for name, start, stop, used in self.hook_drafts
        ]

        models: list[MongooseModel] = []
        for name, var, inline, ln in self.model_drafts:
            fields = inline if inline is not None else self.schemas.get(var or "", [])
            models.append(
                MongooseModel(
                    name=name, file=self.rel, line=ln, schema_var=var, fields=fields,
                    refs=[ModelRef(field=f.name, ref=f.ref) for f in fields if f.ref],
                )
            )

        for name in self.exported:
            if name in self.symbols:
                self.symbols[name].exported = True
            else:
                self.symbols[name] = SymbolInfo(name=name, kind="const", line=1, exported=True)
        exports = sorted(self.exported | ({"default"} if self.has_default_export else set()))

        info = FileInfo(
            path=self.rel, hash=self.sha, language=LANG_BY_EXT.get(self.ext, "js"),  # type: ignore[arg-type]
            size=len(self.source), loc=self.source.count(b"\n") + 1, imports=imports,
            exports=exports, symbols=sorted(self.symbols.values(), key=lambda s: (s.line, s.name)),
            has_syntax_errors=has_errors,
        )
        return FileFacts(
            info=info, routes=routes, mounts=mounts, router_vars=dict(self.router_vars),
            exported_router=exported_router, models=models, sql=self.sql, api_calls=calls,
            components=self.comp_drafts, hooks=hooks, bindings=dict(self.bindings),
        )


def extract_file(rel: str, source: bytes, sha: str, ext: str) -> FileFacts:
    return _Extractor(rel, source, sha, ext).run()