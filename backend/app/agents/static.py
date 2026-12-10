"""Static Analysis Agent: ESLint, tsc --noEmit, npm audit (sandbox) + secrets and unused-exports (host, read-only)."""

import asyncio
import base64
import json
import posixpath
import re
import shlex
from collections import Counter
from pathlib import Path

from app.agents.base import BaseAgent
from app.agents.context import AgentContext, rel_to_module
from app.agents.contract import AgentIssue, AgentResult
from app.agents.parsers import SEVERITY_RANK, parse_eslint, parse_npm_audit, parse_tsc
from app.agents.static_checks import iter_source_files, scan_secrets, unused_exports
from app.models.stack import ModuleProfile
from app.services.sandbox import SandboxCommand, SandboxError

LINT_EXTS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
JS_EXTS = (".js", ".jsx", ".mjs", ".cjs")
ESLINT_CONFIG_FILES = (
    "eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts",
    ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml",
)
MAX_LISTED_TARGETS = 200

# Default config: no imports (ESM imports cannot see globally installed packages), JS/JSX only.
DEFAULT_ESLINT_CONFIG = """\
const globals = {};
for (const n of ["console","process","require","module","exports","__dirname","__filename","Buffer",
  "setTimeout","clearTimeout","setInterval","clearInterval","setImmediate","clearImmediate","queueMicrotask",
  "global","window","document","navigator","location","history","localStorage","sessionStorage","fetch",
  "Headers","Request","Response","URL","URLSearchParams","FormData","Blob","File","FileReader",
  "AbortController","Event","CustomEvent","EventTarget","TextEncoder","TextDecoder","performance","atob",
  "btoa","alert","confirm","prompt","requestAnimationFrame","cancelAnimationFrame","WebSocket","crypto",
  "structuredClone","IntersectionObserver","ResizeObserver","MutationObserver","HTMLElement","Element","Node",
  "getComputedStyle","matchMedia","MessageChannel"]) globals[n] = "readonly";
export default [
  { ignores: ["**/node_modules/**", "**/dist/**", "**/build/**", "**/coverage/**", "**/__uml_tests__/**", "**/.uml-*"] },
  {
    files: ["**/*.{js,jsx,mjs,cjs}"],
    languageOptions: { ecmaVersion: "latest", sourceType: "module", globals, parserOptions: { ecmaFeatures: { jsx: true } } },
    rules: {
      "no-undef": "error", "no-const-assign": "error", "no-dupe-keys": "error", "no-dupe-args": "error",
      "no-func-assign": "error", "no-class-assign": "error", "no-import-assign": "error", "no-redeclare": "error",
      "no-unreachable": "error", "no-self-assign": "error", "no-unsafe-finally": "error", "use-isnan": "error",
      "valid-typeof": "error", "getter-return": "error", "no-dupe-else-if": "error", "no-dupe-class-members": "error",
      "no-unsafe-negation": "error", "no-cond-assign": "error", "no-async-promise-executor": "error",
      "no-empty": "warn", "no-fallthrough": "warn", "no-sparse-arrays": "warn"
    }
  }
];
"""
AUDIT_SCRIPT = (
    "if [ ! -f package-lock.json ] && [ ! -f npm-shrinkwrap.json ]; then "
    "npm install --package-lock-only --ignore-scripts --no-audit --no-fund >/dev/null 2>&1; fi; "
    "npm audit --json; exit 0"
)


def has_eslint_config(mod_dir: Path) -> bool:
    if any((mod_dir / n).is_file() for n in ESLINT_CONFIG_FILES):
        return True
    try:
        return "eslintConfig" in json.loads((mod_dir / "package.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False


def tsconfig_projects(mod_dir: Path) -> list[str]:
    cfg = mod_dir / "tsconfig.json"
    if not cfg.is_file():
        return []
    try:
        text = re.sub(r"/\*.*?\*/|(?m:^\s*//.*$)", "", cfg.read_text(encoding="utf-8-sig"), flags=re.S)
        data = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))
    except (OSError, ValueError):
        return ["tsconfig.json"]
    refs = data.get("references") if isinstance(data, dict) else None
    found: list[str] = []
    if isinstance(refs, list):
        for ref in refs:
            p = ref.get("path") if isinstance(ref, dict) else None
            if not isinstance(p, str):
                continue
            n = posixpath.normpath(p.replace("\\", "/"))
            n = n if n.endswith(".json") else posixpath.join(n, "tsconfig.json")
            if not n.startswith(("..", "/")) and (mod_dir / n).is_file():
                found.append(n)
    return found or ["tsconfig.json"]


def eslint_script(has_cfg: bool, targets: str, js_targets: str) -> str:
    b64 = base64.b64encode(DEFAULT_ESLINT_CONFIG.encode()).decode()
    lines = [
        f"printf %s '{b64}' | base64 -d > .uml-eslint.config.mjs",
        "ESL=eslint; if [ -x node_modules/.bin/eslint ]; then ESL=node_modules/.bin/eslint; fi",
    ]
    if has_cfg:
        lines.append(
            f"$ESL --format json {targets} > .uml-eslint.out 2> .uml-eslint.err; c=$?; "
            "if [ $c -lt 2 ]; then cat .uml-eslint.out; exit 0; fi; echo UML_CONFIG_FALLBACK >&2"
        )
    lines.append(
        f"eslint --format json -c .uml-eslint.config.mjs --no-config-lookup {js_targets}; exit 0"
        if js_targets
        else "echo '[]'"
    )
    return "\n".join(lines)


def tsc_script(projects: list[str]) -> str:
    lines = ["T=tsc; if [ -x node_modules/.bin/tsc ]; then T=node_modules/.bin/tsc; fi"]
    lines += [f"$T --noEmit --pretty false -p {shlex.quote(p)}" for p in projects]
    lines.append("exit 0")
    return "\n".join(lines)


def lint_targets(files: list[str] | None) -> tuple[str, str]:
    if files is None or len(files) > MAX_LISTED_TARGETS:
        return ".", "."
    lint = [f for f in files if f.lower().endswith(LINT_EXTS)]
    js = [f for f in lint if f.lower().endswith(JS_EXTS)]

    def quote(xs: list[str]) -> str:
        return " ".join(shlex.quote("./" + x) for x in xs)

    return quote(lint), quote(js)


class StaticAnalysisAgent(BaseAgent):
    name = "static"
    description = "ESLint, tsc --noEmit, npm audit, secrets-in-code scan and unused-exports check."

    @classmethod
    def applicability(cls, ctx: AgentContext) -> str | None:
        if not ctx.stack_profile.modules:
            return "No package.json found: nothing to analyze."
        return super().applicability(ctx)

    # ------------------------------------------------------------------ planning
    @staticmethod
    def _scoped(ctx: AgentContext, m: ModuleProfile) -> list[str] | None:
        if ctx.scope_files is None:
            return None
        return [
            rel_to_module(p, m.path)
            for p in ctx.scope_files
            if (mm := ctx.module_for(p)) is not None and mm.path == m.path
        ]

    def _plan(self, ctx: AgentContext) -> tuple[list[SandboxCommand], dict[str, tuple[str, ModuleProfile, bool]]]:
        commands: list[SandboxCommand] = []
        meta: dict[str, tuple[str, ModuleProfile, bool]] = {}
        for m in ctx.stack_profile.modules:
            mod_dir = ctx.root / m.path
            files = self._scoped(ctx, m)
            has_cfg = has_eslint_config(mod_dir)
            if files is None or any(f.lower().endswith(JS_EXTS if not has_cfg else LINT_EXTS) for f in files):
                targets, js_targets = lint_targets(files)
                name = f"eslint:{m.path}"
                commands.append(SandboxCommand(("sh", "-c", eslint_script(has_cfg, targets, js_targets)), m.path, name))
                meta[name] = ("eslint", m, has_cfg)
            projects = tsconfig_projects(mod_dir)
            if projects and (files is None or any(f.lower().endswith(LINT_EXTS) for f in files)):
                name = f"tsc:{m.path}"
                commands.append(SandboxCommand(("sh", "-c", tsc_script(projects)), m.path, name))
                meta[name] = ("tsc", m, has_cfg)
        return commands, meta

    # ------------------------------------------------------------------- running
    async def run(self, ctx: AgentContext) -> AgentResult:
        s = ctx.settings
        modules = ctx.stack_profile.modules
        metrics: dict = {
            "modules": [m.path for m in modules],
            "scope_files": None if ctx.scope_files is None else len(ctx.scope_files),
            "default_eslint_config": [], "unparsable": [], "timed_out": [],
        }
        counts: Counter[str] = Counter()
        issues: list[AgentIssue] = []

        commands, meta = self._plan(ctx)
        if commands:
            install_dirs = [m.path for m in modules]
            res = await ctx.sandbox.run(ctx.project_id, commands, install=True, install_dirs=install_dirs)
            if res.error == "install_failed":
                failed = next((st for st in res.steps if st.phase == "install" and not st.passed()), None)
                where = failed.name.split(":", 1)[-1] if failed else install_dirs[0]
                issues.append(
                    AgentIssue(
                        severity="medium", file=posixpath.normpath(posixpath.join(where, "package.json")), line=1,
                        title="Dependencies could not be installed",
                        evidence=((failed.stderr or failed.stdout)[-400:] if failed else "npm install failed"),
                        suggested_fix="Fix the dependency versions or lockfile so that `npm ci` succeeds.",
                    )
                )
                metrics["install_failed"] = True
                res = await ctx.sandbox.run(ctx.project_id, commands, install=False, install_dirs=install_dirs)
            for step in res.steps:
                if step.phase != "command" or step.name not in meta:
                    continue
                tool, m, has_cfg = meta[step.name]
                if step.timed_out:
                    metrics["timed_out"].append(step.name)
                parsed = parse_eslint(step.stdout) if tool == "eslint" else parse_tsc(step.stdout, m.path)
                if parsed is None:
                    metrics["unparsable"].append(step.name)
                    continue
                if tool == "eslint" and (not has_cfg or "UML_CONFIG_FALLBACK" in step.stderr):
                    metrics["default_eslint_config"].append(m.path)
                for issue in parsed:
                    if ctx.in_scope(issue.file):
                        issues.append(issue)
                        counts[tool] += 1

        audit_issues = await self._audit(ctx, metrics)
        issues += audit_issues
        counts["npm_audit"] += len(audit_issues)

        files = iter_source_files(ctx.root) if ctx.scope_files is None else ctx.scope_files
        metrics["files_scanned"] = len(files)
        secrets = await asyncio.to_thread(scan_secrets, ctx.root, files)
        counts["secrets"] += len(secrets)
        issues += secrets
        entries = {e for m in modules for e in m.entry_files}
        unused = unused_exports(ctx.code_map, entries, None if ctx.scope_files is None else set(ctx.scope_files))
        counts["unused_exports"] += len(unused)
        issues += unused

        seen: set[tuple[str, int, str]] = set()
        unique: list[AgentIssue] = []
        for i in sorted(issues, key=lambda x: (SEVERITY_RANK[x.severity], x.file, x.line)):
            if (i.file, i.line, i.title) not in seen:
                seen.add((i.file, i.line, i.title))
                unique.append(i)
        metrics["issues_by_tool"] = dict(counts)
        metrics["truncated"] = max(0, len(unique) - s.agent_static_max_issues)
        unique = unique[: s.agent_static_max_issues]
        status = "failed" if any(i.severity != "low" for i in unique) else "passed"  # low-only findings do not fail
        return AgentResult(agent=self.name, status=status, issues=unique, metrics=metrics)

    async def _audit(self, ctx: AgentContext, metrics: dict) -> list[AgentIssue]:
        if not ctx.settings.sandbox_allow_install_network:
            metrics["audit"] = "skipped: SANDBOX_ALLOW_INSTALL_NETWORK=false"
            return []
        mods = [
            m for m in ctx.stack_profile.modules
            if m.dependencies and (
                ctx.scope_files is None
                or any((mm := ctx.module_for(p)) is not None and mm.path == m.path for p in ctx.scope_files)
            )
        ]
        if not mods:
            metrics["audit"] = "skipped: no module with dependencies in scope"
            return []
        cmds = [SandboxCommand(("sh", "-c", AUDIT_SCRIPT), m.path, f"audit:{m.path}") for m in mods]
        try:
            # Network is on only here: lockfile metadata + registry advisories. No project code or scripts run.
            res = await ctx.sandbox.run(
                ctx.project_id, cmds, files_scope=[], install=False,
                install_dirs=[m.path for m in mods], network=True,
            )
        except SandboxError as exc:
            metrics["audit"] = f"error: {exc}"
            return []
        out: list[AgentIssue] = []
        failed: list[str] = []
        by_name = {m.path: m for m in mods}
        for step in res.steps:
            path = step.name.split(":", 1)[-1]
            parsed = parse_npm_audit(step.stdout, by_name[path].path) if path in by_name else None
            if parsed is None:
                failed.append(step.name)
            else:
                out += parsed
        metrics["audit"] = "ran" if not failed else f"ran; unparsable: {', '.join(failed)}"
        return out