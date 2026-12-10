"""Shared context passed to every agent."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.core.config import Settings
from app.models.codemap import CodeMap
from app.models.sandbox import SandboxResult
from app.models.stack import ModuleProfile, StackProfile
from app.services.llm import LLMService
from app.services.sandbox import SandboxCommand, arun_in_sandbox


class SandboxPort(Protocol):
    async def run(
        self,
        project_id: str,
        commands: Sequence[str | SandboxCommand],
        *,
        files_scope: Sequence[str] | None = None,
        install: bool = True,
        install_dirs: Sequence[str] = (".",),
        network: bool = False,
        timeout: int | None = None,
        stop_on_failure: bool = False,
    ) -> SandboxResult: ...


class SandboxClient:
    """Production SandboxPort: delegates to the Docker sandbox runner (Week 2)."""

    async def run(
        self,
        project_id: str,
        commands: Sequence[str | SandboxCommand],
        *,
        files_scope: Sequence[str] | None = None,
        install: bool = True,
        install_dirs: Sequence[str] = (".",),
        network: bool = False,
        timeout: int | None = None,
        stop_on_failure: bool = False,
    ) -> SandboxResult:
        return await arun_in_sandbox(
            project_id, None, list(commands), files_scope, timeout, None, None, network,
            install=install, install_dirs=list(install_dirs), stop_on_failure=stop_on_failure,
        )


def rel_to_module(path: str, module_path: str) -> str:
    return path if module_path == "." else path[len(module_path) + 1 :]


@dataclass
class AgentContext:
    project_id: str
    root: Path  # project root: the same root the CodeMap and the sandbox use
    stack_profile: StackProfile
    code_map: CodeMap
    sandbox: SandboxPort
    settings: Settings
    llm: LLMService | None = None
    scope_files: list[str] | None = None  # root-relative paths; None = whole project
    _scope: frozenset[str] | None = field(init=False, repr=False, default=None)

    def __post_init__(self) -> None:
        self._scope = frozenset(self.scope_files) if self.scope_files is not None else None

    def in_scope(self, path: str) -> bool:
        return self._scope is None or path in self._scope

    def module_for(self, path: str) -> ModuleProfile | None:
        best: ModuleProfile | None = None
        for m in self.stack_profile.modules:
            if m.path == "." or path == m.path or path.startswith(m.path + "/"):
                if best is None or len(m.path) > len(best.path) or best.path == ".":
                    best = m
        return best