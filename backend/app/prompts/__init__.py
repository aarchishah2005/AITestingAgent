"""Versioned prompt registry. Files: <name>.v<N>.md, placeholders: {{var}}. Latest version wins by default."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_DIR = Path(__file__).parent
_FILE_RE = re.compile(r"^(?P<name>[a-z0-9_]+)\.v(?P<ver>\d+)\.md$")
_VAR_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: int
    body: str

    @property
    def id(self) -> str:
        return f"{self.name}@v{self.version}"

    def render(self, **variables: Any) -> str:
        missing = [v for v in dict.fromkeys(_VAR_RE.findall(self.body)) if v not in variables]
        if missing:
            raise KeyError(f"Prompt {self.id} is missing variables: {', '.join(missing)}")
        return _VAR_RE.sub(lambda m: str(variables[m.group(1)]), self.body)


@lru_cache(maxsize=1)
def _load() -> dict[str, dict[int, str]]:
    found: dict[str, dict[int, str]] = {}
    for path in sorted(_DIR.glob("*.md")):
        match = _FILE_RE.match(path.name)
        if match:
            found.setdefault(match["name"], {})[int(match["ver"])] = path.read_text(encoding="utf-8").strip()
    return found


def get_prompt(name: str, version: int | None = None) -> PromptTemplate:
    versions = _load().get(name)
    if not versions:
        raise KeyError(f"Unknown prompt: {name}")
    chosen = max(versions) if version is None else version
    if chosen not in versions:
        raise KeyError(f"Prompt {name} has no version {chosen}")
    return PromptTemplate(name=name, version=chosen, body=versions[chosen])


def list_prompts() -> dict[str, list[int]]:
    return {name: sorted(v) for name, v in _load().items()}