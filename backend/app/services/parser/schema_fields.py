"""Mongoose schema object literal -> ModelField list."""

from tree_sitter import Node

from app.models.codemap import ModelField
from app.services.parser.ts_utils import compact, object_pairs, string_value, text, unwrap


def parse_schema_fields(obj: Node, prefix: str = "") -> list[ModelField]:
    out: list[ModelField] = []
    for key, value in object_pairs(obj).items():
        out.extend(_fields(f"{prefix}{key}", value))
    return out


def _truthy(node: Node | None) -> bool:
    n = unwrap(node)
    if n is None:
        return False
    if n.type == "array":  # required: [true, 'message']
        first = next((c for c in n.named_children if c.type != "comment"), None)
        return first is not None and text(first) == "true"
    return text(n) == "true"


def _type_name(node: Node) -> tuple[str, bool]:
    n = unwrap(node)
    if n is None:
        return "Mixed", False
    if n.type == "array":
        inner = next((c for c in n.named_children if c.type != "comment"), None)
        if inner is None:
            return "Mixed", True
        return _type_name(inner)[0], True
    if n.type in ("identifier", "type_identifier"):
        return text(n), False
    if n.type == "member_expression":
        prop = n.child_by_field_name("property")
        return (text(prop) if prop is not None else compact(text(n))), False
    if n.type == "string":
        return string_value(n) or "Mixed", False
    if n.type == "object":
        return "Mixed", False
    return compact(text(n))[:40], False


def _fields(name: str, value: Node) -> list[ModelField]:
    v = unwrap(value)
    if v is None:
        return []
    is_array = False
    if v.type == "array":
        is_array = True
        inner = next((c for c in v.named_children if c.type != "comment"), None)
        if inner is None:
            return [ModelField(name=name, type="Mixed", is_array=True)]
        v = unwrap(inner)
        if v is None:
            return []

    if v.type == "object":
        pairs = object_pairs(v)
        if "type" in pairs:
            type_name, type_is_array = _type_name(pairs["type"])
            ref_node = pairs.get("ref")
            ref = (string_value(ref_node) or compact(text(ref_node))[:60]) if ref_node is not None else None
            return [
                ModelField(
                    name=name,
                    type=type_name,
                    required=_truthy(pairs.get("required")),
                    unique=_truthy(pairs.get("unique")),
                    ref=ref,
                    is_array=is_array or type_is_array,
                )
            ]
        nested = parse_schema_fields(v, prefix=f"{name}.")
        return nested or [ModelField(name=name, type="Object", is_array=is_array)]

    if v.type in ("identifier", "type_identifier", "member_expression", "string"):
        type_name, _ = _type_name(v)
        return [ModelField(name=name, type=type_name, is_array=is_array)]
    if v.type == "new_expression":
        return [ModelField(name=name, type="Subdocument", is_array=is_array)]
    return [ModelField(name=name, type="Mixed", is_array=is_array)]