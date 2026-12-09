"""tree-sitter helpers shared by the extractors."""

import threading
from collections.abc import Iterator
from functools import lru_cache

import tree_sitter_javascript as _ts_js
import tree_sitter_typescript as _ts_ts
from tree_sitter import Language, Node, Parser

JS_EXTS = frozenset({".js", ".jsx", ".mjs", ".cjs"})
TS_EXTS = frozenset({".ts", ".mts", ".cts"})
TSX_EXTS = frozenset({".tsx"})
PARSEABLE_EXTS = JS_EXTS | TS_EXTS | TSX_EXTS

# `function` is the pre-0.23 grammar name for function_expression; both are accepted.
FUNCTION_TYPES = frozenset(
    {
        "function_declaration",
        "generator_function_declaration",
        "function_expression",
        "function",
        "generator_function",
        "arrow_function",
    }
)
ENCLOSING_TYPES = FUNCTION_TYPES | {"method_definition"}
_WRAPPERS = frozenset(
    {"parenthesized_expression", "as_expression", "satisfies_expression", "non_null_expression"}
)
NAME_WRAPPERS = frozenset(
    {"memo", "forwardRef", "React.memo", "React.forwardRef", "observer", "useCallback", "useMemo"}
)

_local = threading.local()


def grammar_for(ext: str) -> str:
    if ext in TSX_EXTS:
        return "tsx"
    if ext in TS_EXTS:
        return "typescript"
    return "javascript"


@lru_cache(maxsize=3)
def _language(name: str) -> Language:
    if name == "typescript":
        return Language(_ts_ts.language_typescript())
    if name == "tsx":
        return Language(_ts_ts.language_tsx())
    return Language(_ts_js.language())


def get_parser(name: str) -> Parser:
    """Parsers are not thread-safe: keep one per thread and grammar."""
    parsers: dict[str, Parser] | None = getattr(_local, "parsers", None)
    if parsers is None:
        parsers = {}
        _local.parsers = parsers
    if name not in parsers:
        parsers[name] = Parser(_language(name))
    return parsers[name]


def walk(node: Node) -> Iterator[Node]:
    """Pre-order (source order), iterative so deep ASTs cannot hit the recursion limit."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


def compact(value: str) -> str:
    return " ".join(value.split())


def field_text(node: Node, name: str) -> str | None:
    child = node.child_by_field_name(name)
    return text(child) if child is not None else None


def line(node: Node) -> int:
    return node.start_point[0] + 1


def end_line(node: Node) -> int:
    return node.end_point[0] + 1


def unwrap(node: Node | None) -> Node | None:
    while node is not None and node.type in _WRAPPERS and node.named_children:
        node = node.named_children[0]
    return node


def string_value(node: Node | None) -> str | None:
    node = unwrap(node)
    if node is None:
        return None
    if node.type in ("string", "template_string"):
        raw = text(node)
        return raw[1:-1] if len(raw) >= 2 else ""
    return None


def has_substitution(node: Node) -> bool:
    return node.type == "template_string" and any(
        c.type == "template_substitution" for c in node.children
    )


def call_args(node: Node) -> list[Node]:
    args = node.child_by_field_name("arguments")
    if args is None or args.type != "arguments":
        return []
    return [c for c in args.named_children if c.type != "comment"]


def object_pairs(node: Node) -> dict[str, Node]:
    out: dict[str, Node] = {}
    for child in node.named_children:
        if child.type == "pair":
            key = child.child_by_field_name("key")
            value = child.child_by_field_name("value")
            if key is None or value is None:
                continue
            name = string_value(key) if key.type == "string" else text(key)
            if name:
                out[name] = value
        elif child.type == "shorthand_property_identifier":
            out[text(child)] = child
    return out


def flatten_handlers(nodes: list[Node]) -> list[Node]:
    out: list[Node] = []
    for node in nodes:
        n = unwrap(node)
        if n is None:
            continue
        if n.type == "array":
            out.extend(c for c in n.named_children if c.type != "comment")
        else:
            out.append(n)
    return out


def label(node: Node | None, depth: int = 0) -> str:
    """Short human-readable name for a handler/middleware/path expression."""
    n = unwrap(node)
    if n is None:
        return ""
    if n.type in FUNCTION_TYPES:
        return "<inline>"
    if n.type in ("identifier", "member_expression", "property_identifier", "nested_identifier", "this"):
        return compact(text(n))
    if n.type == "call_expression":
        callee = compact(text(n.child_by_field_name("function")))[:60]
        args = call_args(n)
        if callee == "require" and args:
            return f"require({string_value(args[0]) or ''})"
        if depth < 2 and args:
            return f"{callee}({label(args[0], depth + 1)})"
        return f"{callee}()"
    return compact(text(n))[:60]


def function_name(fn: Node) -> str | None:
    """Name of a function node: its own name, or the variable/property it is assigned to."""
    own = fn.child_by_field_name("name")
    if own is not None:
        return text(own)
    cur = fn
    parent = cur.parent
    while parent is not None:
        if parent.type in _WRAPPERS:
            cur, parent = parent, parent.parent
        elif (
            parent.type == "arguments"
            and parent.parent is not None
            and parent.parent.type == "call_expression"
        ):
            call = parent.parent
            if compact(text(call.child_by_field_name("function"))) not in NAME_WRAPPERS:
                return None
            cur, parent = call, call.parent
        else:
            break
    if parent is None:
        return None
    if parent.type == "variable_declarator":
        nm = parent.child_by_field_name("name")
        return text(nm) if nm is not None and nm.type == "identifier" else None
    if parent.type == "pair":
        key = parent.child_by_field_name("key")
        return text(key) if key is not None else None
    if parent.type == "assignment_expression":
        left = parent.child_by_field_name("left")
        return compact(text(left)).split(".")[-1] if left is not None else None
    if parent.type in ("public_field_definition", "field_definition"):
        nm = parent.child_by_field_name("name") or parent.child_by_field_name("property")
        return text(nm) if nm is not None else None
    return None


def enclosing_function(node: Node) -> str | None:
    cur = node.parent
    while cur is not None:
        if cur.type in ENCLOSING_TYPES:
            name = function_name(cur)
            if name:
                return name
        cur = cur.parent
    return None


def unwrap_function(node: Node | None, depth: int = 0) -> Node | None:
    """Return the function node of `() => {}`, `function(){}`, `memo(() => {})`, `forwardRef(...)`."""
    n = unwrap(node)
    if n is None:
        return None
    if n.type in FUNCTION_TYPES:
        return n
    if n.type == "call_expression" and depth < 3:
        callee = compact(text(n.child_by_field_name("function")))
        if callee in NAME_WRAPPERS:
            args = call_args(n)
            if args:
                return unwrap_function(args[0], depth + 1)
    return None