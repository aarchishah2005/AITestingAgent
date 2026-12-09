from typing import Literal

from app.models.base import CamelModel

Role = Literal["frontend", "backend", "fullstack", "unknown"]
Language = Literal["ts", "js", "mixed"]
PackageManager = Literal["npm", "yarn", "pnpm", "bun"]
DbKind = Literal["mongodb", "mysql"]


class DatabaseUsage(CamelModel):
    kind: DbKind
    driver: str
    module_dir: str


class ModuleProfile(CamelModel):
    path: str
    name: str | None = None
    role: Role
    package_manager: PackageManager
    language: Language
    frameworks: list[str] = []
    databases: list[DatabaseUsage] = []
    entry_files: list[str] = []
    scripts: dict[str, str] = {}
    test_tools: list[str] = []
    dependencies: list[str] = []
    ts_file_count: int = 0
    js_file_count: int = 0


class FileStats(CamelModel):
    total_files: int
    by_extension: dict[str, int]


class StackProfile(CamelModel):
    root_dir: str
    frontend_dir: str | None = None
    backend_dir: str | None = None
    is_monorepo: bool = False
    modules: list[ModuleProfile] = []
    package_managers: list[str] = []
    languages: list[str] = []
    frameworks: list[str] = []
    databases: list[DatabaseUsage] = []
    file_stats: FileStats
    warnings: list[str] = []