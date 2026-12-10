"""Unit Test Agent: Gemini writes tests, the sandbox runs them, Gemini classifies failures.

Generated tests live only in the sandbox copy (`<module>/__uml_tests__`), never in the user's workspace.
Only failures classified as genuine app bugs become Issues; bad tests get one repair attempt.
"""

import asyncio
import json
import posixpath
import re
from dataclasses import dataclass

from app.agents.base import BaseAgent
from app.agents.context import AgentContext
from app.agents.contract import AgentIssue, AgentResult
from app.agents.jsrunner import (
    JEST_CONFIG_NAME, MAX_TEST_BYTES, TESTS_DIR, VITEST_CONFIG_NAME,
    jest_config, pick_framework, run_command, vitest_config, write_file_command,
)
from app.agents.parsers import CaseResult, RunSummary, extract_marked, parse_test_results, strip_ansi
from app.agents.schemas import FailureClassification, FailureVerdict, UnitTestGenOutput
from app.agents.unit_targets import Target, rel_import, select_targets
from app.models.codemap import CodeMap
from app.models.stack import ModuleProfile
from app.prompts import get_prompt
from app.services.llm.backend import LLMError
from app.services.sandbox import SandboxError

GEN, CLASSIFY, SYSTEM = "unit_test_gen", "unit_test_classify", "unit_test_system"
MOCK_PACKAGES = frozenset(
    {"mongoose", "mongodb", "mysql", "mysql2", "pg", "redis", "ioredis", "axios", "node-fetch", "got",
     "superagent", "undici", "sequelize", "knex"}
)
PROMPT_LIBS = frozenset(
    {"@testing-library/react", "@testing-library/jest-dom", "react", "react-dom", "supertest", "mongoose",
     "mysql2", "axios", "express"}
)
_MOCK_CALL = re.compile(r"\b(?:jest|vi)\.(?:mock|doMock|fn|spyOn|stubGlobal)\b")
_HAS_TEST = re.compile(r"\b(?:it|test)\s*\(")
_FORBIDDEN = re.compile(r"child_process|process\.exit|execSync|\bspawn\s*\(")
SEVERITIES = ("low", "medium", "high", "critical")


@dataclass
class _Generated:
    target: Target
    test_rel: str  # relative to the module dir
    code: str

    @property
    def file_name(self) -> str:
        return self.test_rel.rsplit("/", 1)[-1]


# ----------------------------------------------------------------- helpers
def clean_code(code: str) -> str:
    lines = code.strip().splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _pkg(source: str) -> str:
    parts = source.split("/")
    return "/".join(parts[:2]) if source.startswith("@") and len(parts) > 1 else parts[0]


def needs_mocks(target: Target, cm: CodeMap) -> bool:
    by_path = {f.path: f for f in cm.files}
    for imp in by_path[target.path].imports:
        if imp.external and _pkg(imp.source) in MOCK_PACKAGES:
            return True
        if imp.resolved and imp.resolved in by_path and by_path[imp.resolved].role == "model":
            return True
    return any(q.file == target.path for q in cm.sql_queries) or any(c.file == target.path for c in cm.api_calls)


def validate_generated(code: str, target: Target, cm: CodeMap) -> str | None:
    if not code.strip():
        return "the test file is empty"
    if len(code.encode("utf-8")) > MAX_TEST_BYTES:
        return "the test file is too large"
    if not _HAS_TEST.search(code):
        return "the file contains no tests (it( or test( calls)"
    if _FORBIDDEN.search(code):
        return "tests must not spawn processes or call process.exit"
    if needs_mocks(target, cm) and not _MOCK_CALL.search(code):
        return "the target uses a database or HTTP client but the tests do not mock it (use jest.mock/vi.mock)"
    return None


def match_verdict(verdicts: list[FailureVerdict], name: str) -> FailureVerdict | None:
    for v in verdicts:
        if v.test_name == name:
            return v
    low = name.casefold()
    for v in verdicts:
        t = v.test_name.casefold()
        if t == low or (t and (t in low or low in t)):
            return v
    return None


def _read(root, rel: str) -> str | None:
    try:
        path = (root / rel).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _message(case: CaseResult, limit: int = 1200) -> str:
    return strip_ansi("\n".join(case.messages)).strip()[:limit]


def _guess_line(t: Target, test_name: str) -> int:
    for name, line in t.symbols:
        if name.split(".")[-1] and name.split(".")[-1] in test_name:
            return line
    return t.symbols[0][1] if t.symbols else 1


# ------------------------------------------------------------------- agent
class UnitTestAgent(BaseAgent):
    name = "unit_test"
    description = "Gemini-generated Jest/Vitest unit tests run in the sandbox; only genuine app bugs are reported."
    requires_frameworks = ("react", "express", "node")
    needs_llm = True

    @classmethod
    def applicability(cls, ctx: AgentContext) -> str | None:
        reason = super().applicability(ctx)
        if reason:
            return reason
        if not select_targets(ctx):
            return "No testable functions, services, hooks or components in scope."
        return None

    async def run(self, ctx: AgentContext) -> AgentResult:
        if ctx.llm is None or not ctx.llm.configured:
            return AgentResult.error(self.name, "Gemini is not configured (set GEMINI_API_KEY).")
        targets = select_targets(ctx)
        metrics: dict = {
            "targets": len(targets), "generated": 0, "tests_total": 0, "tests_passed": 0, "tests_failed": 0,
            "bad_tests_flagged": 0, "app_bugs": 0, "still_failing_after_retry": 0, "unclassified": 0,
            "llm_tokens": 0, "modules": [], "skipped": [], "errors": [],
        }
        by_module: dict[str, list[Target]] = {}
        for t in targets:
            by_module.setdefault(t.module, []).append(t)
        issues: list[AgentIssue] = []
        for mod_path, tgts in by_module.items():
            module = next(m for m in ctx.stack_profile.modules if m.path == mod_path)
            issues += await self._module(ctx, module, tgts, metrics)
        if metrics["tests_total"] == 0 and metrics["errors"]:
            metrics["error"] = "; ".join(metrics["errors"][:3])
            return AgentResult(agent=self.name, status="error", issues=[], metrics=metrics)
        return AgentResult.from_issues(self.name, issues, metrics)

    # ---------------------------------------------------------------- module
    async def _module(self, ctx: AgentContext, module: ModuleProfile, targets: list[Target], metrics: dict) -> list[AgentIssue]:
        framework = pick_framework(module)
        env = "jsdom" if any(t.kind in ("component", "hook") for t in targets) else "node"
        libs = sorted(set(module.dependencies) & PROMPT_LIBS)
        used: set[str] = set()
        slugs: list[str] = []
        for t in targets:
            base = re.sub(r"[^A-Za-z0-9]+", "_", posixpath.splitext(t.path[len(module.path) + 1 :] if module.path != "." else t.path)[0]).strip("_") or "target"
            slug, i = base, 2
            while slug in used:
                slug, i = f"{base}_{i}", i + 1
            used.add(slug)
            slugs.append(slug)

        sem = asyncio.Semaphore(3)

        async def gen(t: Target, slug: str) -> _Generated | None:
            async with sem:
                return await self._generate(ctx, module, t, slug, framework, env, libs, metrics)

        generated = [g for g in await asyncio.gather(*(gen(t, s) for t, s in zip(targets, slugs))) if g is not None]
        metrics["generated"] += len(generated)
        if not generated:
            return []
        metrics["modules"].append({"path": module.path, "framework": framework, "environment": env})

        summary, err = await self._execute(ctx, module, framework, env, {g.test_rel: g.code for g in generated})
        if summary is None:
            metrics["errors"].append(f"{module.path}: {err}")
            return []
        metrics["tests_total"] += summary.total
        metrics["tests_passed"] += summary.passed
        metrics["tests_failed"] += summary.failed

        by_file = {g.file_name: g for g in generated}
        issues: list[AgentIssue] = []
        retry: dict[str, str] = {}
        app_bug_names: dict[str, set[str]] = {}
        bad_per_file: dict[str, int] = {}
        for suite, failed in summary.failing():
            g = by_file.get(suite.file)
            if g is None:
                continue
            cls = await self._classify(ctx, framework, g, failed, metrics)
            if cls is None:
                metrics["unclassified"] += len(failed)
                continue
            names: set[str] = set()
            bad = 0
            for case in failed:
                v = match_verdict(cls.verdicts, case.name)
                if v is not None and v.verdict == "app_bug":
                    issues.append(self._issue(g.target, case, v))
                    names.add(case.name)
                    metrics["app_bugs"] += 1
                elif v is not None and v.verdict == "bad_test":
                    bad += 1
                else:
                    metrics["unclassified"] += 1
            app_bug_names[suite.file] = names
            bad_per_file[suite.file] = bad
            metrics["bad_tests_flagged"] += bad
            if bad:
                fixed = clean_code(cls.fixed_test_code)
                if fixed and validate_generated(fixed, g.target, ctx.code_map) is None:
                    retry[g.test_rel] = fixed
                else:
                    metrics["still_failing_after_retry"] += bad

        if retry:  # one retry for bad tests
            retried = {rel.rsplit("/", 1)[-1] for rel in retry}
            summary2, err2 = await self._execute(ctx, module, framework, env, retry)
            if summary2 is None:
                metrics["errors"].append(f"{module.path} (retry): {err2}")
                metrics["still_failing_after_retry"] += sum(bad_per_file.get(f, 0) for f in retried)
            else:
                for suite, failed in summary2.failing():
                    skip = app_bug_names.get(suite.file, set())
                    metrics["still_failing_after_retry"] += sum(1 for c in failed if c.name not in skip)
        return issues

    # ------------------------------------------------------------ generation
    async def _generate(
        self, ctx: AgentContext, module: ModuleProfile, t: Target, slug: str, framework: str, env: str,
        libs: list[str], metrics: dict,
    ) -> _Generated | None:
        assert ctx.llm is not None
        source = _read(ctx.root, t.path)
        if source is None:
            metrics["skipped"].append({"file": t.path, "reason": "unreadable"})
            return None
        by_path = {f.path: f for f in ctx.code_map.files}
        info = by_path[t.path]
        ext = {"tsx": "tsx", "ts": "ts", "jsx": "jsx"}.get(t.language, "js")
        test_rel = f"{TESTS_DIR}/{slug}.test.{ext}"
        test_dir = posixpath.join(module.path, TESTS_DIR)
        neighbors = {
            "local": [
                {"mock_path": rel_import(test_dir, i.resolved), "exports": by_path[i.resolved].exports[:10]}
                for i in info.imports
                if i.resolved and i.resolved in by_path
            ][:8],
            "packages": sorted({_pkg(i.source) for i in info.imports if i.external and not i.source.startswith("node:")}),
        }
        template = get_prompt(GEN)
        base = template.render(
            framework=framework, kind=t.kind, target_path=t.path, language=t.language,
            import_path=rel_import(test_dir, t.path), environment=env, libraries=", ".join(libs) or "none",
            neighbors=json.dumps(neighbors), exports=", ".join(t.exports),
            mock_api="vi.mock / vi.fn / vi.spyOn" if framework == "vitest" else "jest.mock / jest.fn / jest.spyOn",
            source=source,
        )
        system = get_prompt(SYSTEM).render()
        prompt, problem = base, "unknown"
        for _ in range(2):  # the second attempt repairs a rejected first draft
            try:
                resp = await ctx.llm.generate_structured(
                    prompt, UnitTestGenOutput, system=system, prompt_id=template.id, file_hashes=[t.hash]
                )
            except LLMError as exc:
                metrics["errors"].append(f"generate {t.path}: {exc}")
                return None
            metrics["llm_tokens"] += resp.meta.total_tokens or 0
            code = clean_code(resp.data.tests[0].code) if resp.data.tests else ""
            problem = validate_generated(code, t, ctx.code_map) or ""
            if not problem:
                return _Generated(t, test_rel, code)
            prompt = base + f"\n\nYour previous test file was rejected: {problem}. Return a corrected complete test file."
        metrics["skipped"].append({"file": t.path, "reason": problem})
        return None

    # -------------------------------------------------------------- execution
    async def _execute(
        self, ctx: AgentContext, module: ModuleProfile, framework: str, env: str, files: dict[str, str]
    ) -> tuple[RunSummary | None, str | None]:
        cfg_name, cfg = (
            (VITEST_CONFIG_NAME, vitest_config(env)) if framework == "vitest" else (JEST_CONFIG_NAME, jest_config(env))
        )
        cmds = [write_file_command(module.path, cfg_name, cfg, "write:config")]
        cmds += [write_file_command(module.path, rel, code, f"write:{i}") for i, (rel, code) in enumerate(files.items())]
        cmds.append(run_command(module.path, framework))
        try:
            res = await ctx.sandbox.run(
                ctx.project_id, cmds, install=True, install_dirs=[module.path], network=False, stop_on_failure=True
            )
        except SandboxError as exc:
            return None, f"sandbox: {exc}"
        if res.error == "install_failed":
            bad = next((s for s in res.steps if s.phase == "install" and not s.passed()), None)
            return None, "dependency install failed: " + ((bad.stderr or bad.stdout)[-300:] if bad else "unknown")
        step = next((s for s in res.steps if s.name == "run"), None)
        if step is None:
            return None, "test run did not start"
        if step.timed_out:
            return None, "test run timed out"
        summary = parse_test_results(step.stdout)
        if summary is None:
            detail = extract_marked(step.stdout, "UML_RUNNER_OUTPUT") or step.stderr
            return None, "test runner produced no results: " + strip_ansi(detail)[-600:]
        return summary, None

    # ----------------------------------------------------------- classification
    async def _classify(
        self, ctx: AgentContext, framework: str, g: _Generated, failed: list[CaseResult], metrics: dict
    ) -> FailureClassification | None:
        assert ctx.llm is not None
        template = get_prompt(CLASSIFY)
        prompt = template.render(
            framework=framework, target_path=g.target.path, source=_read(ctx.root, g.target.path) or "",
            test_path=g.test_rel, test_code=g.code,
            failures=json.dumps([{"name": c.name, "message": _message(c)} for c in failed], ensure_ascii=False),
        )
        try:
            resp = await ctx.llm.generate_structured(
                prompt, FailureClassification, system=get_prompt(SYSTEM).render(),
                prompt_id=template.id, file_hashes=[g.target.hash],
            )
        except LLMError as exc:
            metrics["errors"].append(f"classify {g.target.path}: {exc}")
            return None
        metrics["llm_tokens"] += resp.meta.total_tokens or 0
        return resp.data

    @staticmethod
    def _issue(t: Target, case: CaseResult, v: FailureVerdict) -> AgentIssue:
        severity = v.severity.lower() if v.severity.lower() in SEVERITIES else "medium"
        line = v.line if 1 <= v.line <= max(t.loc, 1) else _guess_line(t, case.name)
        return AgentIssue(
            severity=severity, file=t.path, line=line,
            title=(" ".join(v.reason.split()) or f"Unit test failed: {case.name}")[:200],
            evidence=f"Test '{case.name}' failed: {_message(case, 600)}",
            suggested_fix=" ".join(v.suggested_fix.split()) or "Review the logic exercised by this test.",
        )