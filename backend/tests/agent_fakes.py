import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.agents.context import AgentContext
from app.core.config import Settings
from app.models.sandbox import SandboxResult, StepResult
from app.services.analyzer import analyze_workspace
from app.services.llm.backend import RawResponse
from app.services.llm.service import LLMService
from app.services.parser import build_codemap
from app.services.sandbox import SandboxCommand
from tests.fakes import InMemoryLLMCache

PID = "0" * 32


def step(name: str, stdout: str = "", stderr: str = "", exit_code: int = 0, phase: str = "command") -> StepResult:
    return StepResult(
        name=name, phase=phase, command=["sh"], workdir=".", network=False, exit_code=exit_code,
        duration_s=0.1, stdout=stdout, stderr=stderr,
    )


def result(steps: list[StepResult], error: str | None = None) -> SandboxResult:
    return SandboxResult(
        project_id=PID, image="img", ok=error is None and all(s.passed() for s in steps), steps=steps, error=error
    )


def cmd_name(c: Any) -> str:
    return c.name if isinstance(c, SandboxCommand) else str(c)


class FakeSandbox:
    """handler(call_index, commands, kwargs) -> SandboxResult"""

    def __init__(self, handler: Callable[[int, list[Any], dict[str, Any]], SandboxResult]) -> None:
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    async def run(self, project_id: str, commands: Any, **kw: Any) -> SandboxResult:
        cmds = list(commands)
        self.calls.append({"commands": cmds, **kw})
        return self.handler(len(self.calls) - 1, cmds, kw)


def echo_handler(stdout: str = "[]") -> Callable[..., SandboxResult]:
    return lambda i, cmds, kw: result([step(cmd_name(c), stdout) for c in cmds])


class FnBackend:
    model = "fake-model"

    def __init__(self, fn: Callable[[str], str]) -> None:
        self.fn = fn
        self.prompts: list[str] = []

    async def complete(self, *, prompt: str, system: Any, schema: Any, temperature: float,
                       timeout_s: float, max_output_tokens: int) -> RawResponse:
        self.prompts.append(prompt)
        return RawResponse(text=self.fn(prompt), input_tokens=1, output_tokens=1, total_tokens=2)


def make_llm(fn: Callable[[str], str]) -> tuple[LLMService, FnBackend]:
    backend = FnBackend(fn)
    return LLMService(backend, InMemoryLLMCache(), Settings(_env_file=None)), backend


def make_ctx(tmp_path: Path, tree: dict[str, str], write_tree: Any, *, sandbox: Any = None, llm: Any = None,
             scope: list[str] | None = None, **settings: Any) -> AgentContext:
    write_tree(tmp_path, {"README.md": "x", **tree})  # a top-level file stops wrapper-folder descent
    return AgentContext(
        project_id=PID, root=tmp_path, stack_profile=analyze_workspace(tmp_path),
        code_map=build_codemap(PID, tmp_path), sandbox=sandbox or FakeSandbox(echo_handler()),
        settings=Settings(_env_file=None, **settings), llm=llm, scope_files=scope,
    )


def jest_json(suites: dict[str, list[tuple[str, str, str]]]) -> str:
    """suites: {file name: [(test name, status, failure message)]}"""
    results = [
        {
            "name": f"/work/backend/__uml_tests__/{name}",
            "status": "failed" if any(c[1] == "failed" for c in cases) else "passed",
            "message": "",
            "assertionResults": [
                {"fullName": n, "title": n, "status": s, "failureMessages": [m] if m else []} for n, s, m in cases
            ],
        }
        for name, cases in suites.items()
    ]
    return "<<UML_RESULTS>>\n" + json.dumps({"testResults": results})