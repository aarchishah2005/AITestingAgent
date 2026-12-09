from datetime import datetime
from typing import Literal

from app.models.base import CamelModel

FileRole = Literal["route", "controller", "service", "model", "component", "hook", "other"]


class ImportInfo(CamelModel):
    source: str
    resolved: str | None = None
    names: list[str] = []
    kind: Literal["esm", "cjs", "dynamic", "reexport"] = "esm"
    external: bool = False


class SymbolInfo(CamelModel):
    name: str
    kind: Literal["function", "class", "method", "const"]
    line: int
    exported: bool = False


class FileInfo(CamelModel):
    path: str
    hash: str
    language: Literal["js", "jsx", "ts", "tsx"]
    size: int
    loc: int
    role: FileRole = "other"
    imports: list[ImportInfo] = []
    exports: list[str] = []
    symbols: list[SymbolInfo] = []
    has_syntax_errors: bool = False


class RouteInfo(CamelModel):
    method: str
    path: str  # as declared in the file
    full_path: str  # with router.use / app.use prefixes resolved
    handler: str | None = None
    middleware: list[str] = []
    file: str
    line: int
    router: str  # variable name of the router/app it was declared on


class MountInfo(CamelModel):
    file: str
    line: int
    router_var: str
    prefix: str
    target: str
    target_file: str


class ControllerInfo(CamelModel):
    file: str
    name: str
    functions: list[SymbolInfo] = []


class ServiceInfo(ControllerInfo):
    pass


class ModelField(CamelModel):
    name: str
    type: str
    required: bool = False
    unique: bool = False
    ref: str | None = None
    is_array: bool = False


class ModelRef(CamelModel):
    field: str
    ref: str


class MongooseModel(CamelModel):
    name: str
    file: str
    line: int
    schema_var: str | None = None
    fields: list[ModelField] = []
    refs: list[ModelRef] = []


class SqlQuery(CamelModel):
    file: str
    line: int
    operation: str
    tables: list[str] = []
    sql: str
    dynamic: bool = False  # string interpolation/concatenation (injection risk)
    client: str
    function: str | None = None


class ApiCall(CamelModel):
    client: str  # fetch | axios | local axios instance | api-like client name
    method: str
    url: str
    file: str
    line: int
    function: str | None = None


class ChildRef(CamelModel):
    name: str
    file: str | None = None


class ComponentInfo(CamelModel):
    name: str
    file: str
    line: int
    end_line: int
    kind: Literal["function", "class"] = "function"
    props: list[str] = []
    hooks: list[str] = []
    children: list[ChildRef] = []
    api_calls: list[ApiCall] = []
    is_default_export: bool = False


class HookInfo(CamelModel):
    name: str
    file: str
    line: int
    hooks_used: list[str] = []
    api_calls: list[ApiCall] = []


class GraphEdge(CamelModel):
    source: str
    target: str


class CodeMap(CamelModel):
    project_id: str
    root_dir: str
    fingerprint: str
    generated_at: datetime
    stats: dict[str, int] = {}
    files: list[FileInfo] = []
    routes: list[RouteInfo] = []
    mounts: list[MountInfo] = []
    controllers: list[ControllerInfo] = []
    services: list[ServiceInfo] = []
    models: list[MongooseModel] = []
    sql_queries: list[SqlQuery] = []
    components: list[ComponentInfo] = []
    hooks: list[HookInfo] = []
    api_calls: list[ApiCall] = []
    dependency_graph: list[GraphEdge] = []
    external_packages: list[str] = []
    warnings: list[str] = []


class AnalyzeResponse(CamelModel):
    project_id: str
    fingerprint: str
    cached: bool
    stats: dict[str, int]
    warning_count: int