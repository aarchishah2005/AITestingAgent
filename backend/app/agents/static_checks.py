"""Host-side static checks: secrets regex scan and unused-exports check. Files are only read as text."""

import os
import re
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from app.agents.contract import AgentIssue
from app.models.codemap import CodeMap
from app.services.analyzer import IGNORED_DIRS

SCAN_EXTS = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".yml", ".yaml", ".html"})
SKIP_NAMES = frozenset({"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml"})
PLACEHOLDER_RE = re.compile(
    r"(?i)(example|changeme|change_me|your[_-]|xxx|<.*>|\*{3,}|dummy|sample|placeholder|todo|process\.env|\$\{|:(?:password|pass|pwd)@)"
)
SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("Private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"), "critical"),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "critical"),
    ("Stripe live secret key", re.compile(r"\bsk_live_[0-9a-zA-Z]{16,}\b"), "critical"),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"), "critical"),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"), "high"),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "high"),
    ("Database URL with credentials", re.compile(r"\b(?:mongodb(?:\+srv)?|mysql|postgres(?:ql)?)://[^/\s:'\"@]+:[^@\s'\"]+@"), "high"),
    ("JSON Web Token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "medium"),
    (
        "Hard-coded credential",
        re.compile(
            r"""(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)\b['"]?\s*[:=]\s*['"]([^'"\s]{8,})['"]"""
        ),
        "high",
    ),
]
_EXCLUDED = re.compile(r"(\.(test|spec|stories)\.|/(__tests__|__mocks__|__uml_tests__|tests?|e2e)/|\.config\.|\.d\.ts$)", re.I)


def iter_source_files(root: Path) -> list[str]:
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in IGNORED_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in SCAN_EXTS and name not in SKIP_NAMES and not p.is_symlink():
                out.append(p.relative_to(root).as_posix())
    return sorted(out)


def _mask(value: str) -> str:
    return f"{value[:3]}*** ({len(value)} chars)"


def scan_secrets(root: Path, files: Iterable[str], max_bytes: int = 1_000_000) -> list[AgentIssue]:
    out: list[AgentIssue] = []
    root_resolved = root.resolve()
    for rel in files:
        path = root / rel
        try:
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root_resolved):
                continue
            if path.stat().st_size > max_bytes:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for n, line in enumerate(text.splitlines(), start=1):
            if len(line) > 2000:  # minified
                continue
            for kind, pattern, severity in SECRET_PATTERNS:
                m = pattern.search(line)
                if m is None:
                    continue
                value = m.group(1) if m.groups() else m.group(0)
                if kind == "Hard-coded credential" and (PLACEHOLDER_RE.search(value) or "process.env" in line):
                    continue
                if kind == "Database URL with credentials" and PLACEHOLDER_RE.search(m.group(0)):
                    continue
                out.append(
                    AgentIssue(
                        severity=severity, file=rel, line=n, title=f"Possible hard-coded secret: {kind}",
                        evidence=f"{kind} at line {n}: {_mask(value)}",
                        suggested_fix="Remove the value from source, rotate it, and load it from an environment variable or secret manager.",
                    )
                )
                break  # one finding per line
    return out


def unused_exports(
    cm: CodeMap, entry_files: set[str], scope: set[str] | None, max_issues: int = 100
) -> list[AgentIssue]:
    """Exports that no other project file imports. Files nobody imports (entries, pages) are skipped."""
    everything = "*"
    used: dict[str, set[str]] = defaultdict(set)
    imported: set[str] = set()
    for f in cm.files:
        for imp in f.imports:
            if not imp.resolved:
                continue
            imported.add(imp.resolved)
            if imp.kind in ("cjs", "dynamic") or not imp.names or everything in imp.names:
                used[imp.resolved].add(everything)
            else:
                used[imp.resolved].update(imp.names)
    out: list[AgentIssue] = []
    for f in cm.files:
        if scope is not None and f.path not in scope:
            continue
        if f.path in entry_files or f.path not in imported or everything in used[f.path] or _EXCLUDED.search("/" + f.path):
            continue
        unused = [e for e in f.exports if e not in used[f.path]]
        if not unused:
            continue
        lines = {s.name: s.line for s in f.symbols}
        line = min((lines.get(n, 1) for n in unused if n != "default"), default=1)
        names = ", ".join(unused[:6]) + (f" (+{len(unused) - 6} more)" if len(unused) > 6 else "")
        out.append(
            AgentIssue(
                severity="low", file=f.path, line=line, title=f"Unused exports: {names}",
                evidence=f"Not imported by any other file in the project: {names}",
                suggested_fix="Remove the export keyword, or delete the code if it is dead.",
            )
        )
        if len(out) >= max_issues:
            break
    return out