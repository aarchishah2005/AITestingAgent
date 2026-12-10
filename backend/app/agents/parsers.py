"""Parsers for ESLint, tsc, npm audit and Jest/Vitest JSON output. No I/O."""

import json
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from app.agents.contract import AgentIssue

SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def extract_marked(text: str, marker: str) -> str | None:
    tag = f"<<{marker}>>"
    return text.split(tag, 1)[1].strip() if tag in text else None


def _load_json(text: str) -> Any | None:
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    for opener in ("[", "{"):
        i = text.find(opener)
        if i > 0:
            try:
                return json.loads(text[i:])
            except ValueError:
                continue
    return None


def _clean_rel(path: str) -> str:
    p = path.replace("\\", "/")
    if p.startswith("/work/"):
        p = p[len("/work/") :]
    return posixpath.normpath(p)


# ---------------------------------------------------------------- ESLint
ESLINT_BUG_RULES = frozenset(
    {
        "no-undef", "no-const-assign", "no-dupe-keys", "no-dupe-args", "no-func-assign", "no-class-assign",
        "no-import-assign", "no-redeclare", "no-unreachable", "no-self-assign", "no-unsafe-finally",
        "use-isnan", "valid-typeof", "getter-return", "no-dupe-else-if", "no-dupe-class-members",
        "no-unsafe-negation", "no-cond-assign", "no-async-promise-executor",
    }
)
ESLINT_HINTS = {
    "no-undef": "Declare or import the identifier, or fix the typo.",
    "no-unreachable": "Remove the code after the return/throw/break statement.",
    "no-dupe-keys": "Remove or rename the duplicated object key.",
    "no-const-assign": "Use let instead of const, or stop reassigning the variable.",
    "no-empty": "Handle the case, or add a comment explaining why the block is empty.",
}


def parse_eslint(stdout: str) -> list[AgentIssue] | None:
    """None = output was not ESLint JSON."""
    data = _load_json(stdout)
    if not isinstance(data, list):
        return None
    out: list[AgentIssue] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        file = _clean_rel(str(entry.get("filePath", "")))
        if posixpath.basename(file).startswith(".uml-"):
            continue  # our own injected config
        for msg in entry.get("messages") or []:
            rule, text = msg.get("ruleId"), str(msg.get("message", ""))
            if rule is None and text.startswith("File ignored"):
                continue
            level = msg.get("severity", 1)
            fatal = bool(msg.get("fatal")) or (rule is None and level == 2)
            if fatal or (level == 2 and rule in ESLINT_BUG_RULES):
                severity = "high"
            elif level == 2:
                severity = "medium"
            else:
                severity = "low"
            line, col = int(msg.get("line") or 1), int(msg.get("column") or 1)
            hint = ESLINT_HINTS.get(rule or "") or (
                f"See https://eslint.org/docs/latest/rules/{rule}" if rule and "/" not in rule else "Fix the reported problem."
            )
            out.append(
                AgentIssue(
                    severity=severity, file=file, line=line,
                    title=(f"ESLint {rule}: {text}" if rule else f"ESLint: {text}")[:200],
                    evidence=f"{file}:{line}:{col} {text}" + (f" ({rule})" if rule else ""),
                    suggested_fix=hint,
                )
            )
    return out


# ------------------------------------------------------------------- tsc
TSC_RE = re.compile(r"^(?P<file>.+?)\((?P<line>\d+),(?P<col>\d+)\): (?P<sev>error|warning) TS(?P<code>\d+): (?P<msg>.*)$")
LOW_TS = frozenset({2307, 7016, 2688})


def parse_tsc(stdout: str, module_path: str) -> list[AgentIssue]:
    out: list[AgentIssue] = []
    seen: set[tuple[str, int, int]] = set()
    last: AgentIssue | None = None
    for raw in strip_ansi(stdout).splitlines():
        m = TSC_RE.match(raw)
        if m is None:
            if last is not None and raw.startswith("  ") and len(last.evidence) < 400:
                last.evidence += " " + raw.strip()
            continue
        code, line = int(m["code"]), int(m["line"])
        file = posixpath.normpath(posixpath.join(module_path, m["file"].replace("\\", "/")))
        if (file, line, code) in seen:
            last = None
            continue
        seen.add((file, line, code))
        if m["sev"] == "warning" or code in LOW_TS:
            severity = "low"
        elif code < 2000:
            severity = "high"  # syntax errors
        else:
            severity = "medium"
        fix = (
            "Install the missing package or fix the import path (check that dependencies are installed)."
            if code == 2307
            else f"Fix the type error TS{code} reported by TypeScript at this location."
        )
        issue = AgentIssue(
            severity=severity, file=file, line=line, title=f"TypeScript TS{code}: {m['msg']}"[:200],
            evidence=f"{file}({line},{m['col']}): TS{code}: {m['msg']}", suggested_fix=fix,
        )
        out.append(issue)
        last = issue
    return out


# ------------------------------------------------------------- npm audit
AUDIT_SEVERITY = {"critical": "critical", "high": "high", "moderate": "medium", "low": "low", "info": "low"}


def parse_npm_audit(stdout: str, module_path: str) -> list[AgentIssue] | None:
    """None = not an npm audit report (offline, no lockfile, error)."""
    data = _load_json(stdout)
    if not isinstance(data, dict) or "error" in data or not isinstance(data.get("vulnerabilities"), dict):
        return None
    file = posixpath.normpath(posixpath.join(module_path, "package.json"))
    out: list[AgentIssue] = []
    for name, v in data["vulnerabilities"].items():
        if not isinstance(v, dict):
            continue
        severity = AUDIT_SEVERITY.get(str(v.get("severity")), "low")
        titles, urls, via_names = [], [], []
        for via in v.get("via") or []:
            if isinstance(via, dict):
                if via.get("title"):
                    titles.append(str(via["title"]))
                if via.get("url"):
                    urls.append(str(via["url"]))
            else:
                via_names.append(str(via))
        detail = "; ".join(titles) or ("via " + ", ".join(via_names) if via_names else "known vulnerability")
        evidence = f"{name} {v.get('range', '')}: {detail}" + (f" ({urls[0]})" if urls else "")
        fix = v.get("fixAvailable")
        if isinstance(fix, dict):
            fix_text = f"Upgrade {fix.get('name', name)} to {fix.get('version', 'a patched version')}" + (
                " (major upgrade, check for breaking changes)." if fix.get("isSemVerMajor") else "."
            )
        elif fix is True:
            fix_text = "Run `npm audit fix`."
        else:
            fix_text = "No automatic fix is available: replace the package or apply a vendor patch."
        out.append(
            AgentIssue(
                severity=severity, file=file, line=1, title=f"Vulnerable dependency: {name} ({v.get('severity')})",
                evidence=evidence[:500], suggested_fix=fix_text,
            )
        )
    out.sort(key=lambda i: (SEVERITY_RANK[i.severity], i.title))
    return out


# ------------------------------------------------------- Jest/Vitest JSON
@dataclass
class CaseResult:
    name: str
    status: str  # passed | failed
    messages: list[str] = field(default_factory=list)


@dataclass
class SuiteResult:
    file: str  # basename of the test file
    error: str | None
    cases: list[CaseResult]


@dataclass
class RunSummary:
    suites: list[SuiteResult]

    @property
    def passed(self) -> int:
        return sum(c.status == "passed" for s in self.suites for c in s.cases)

    @property
    def failed(self) -> int:
        return sum(c.status == "failed" for s in self.suites for c in s.cases)

    @property
    def total(self) -> int:
        return self.passed + self.failed

    def failing(self) -> list[tuple[SuiteResult, list[CaseResult]]]:
        out = [(s, [c for c in s.cases if c.status == "failed"]) for s in self.suites]
        return [(s, f) for s, f in out if f]


def parse_test_results(stdout: str) -> RunSummary | None:
    raw = extract_marked(stdout, "UML_RESULTS")
    data = _load_json(raw if raw is not None else stdout)
    if not isinstance(data, dict) or not isinstance(data.get("testResults"), list):
        return None
    suites: list[SuiteResult] = []
    for s in data["testResults"]:
        if not isinstance(s, dict):
            continue
        file = posixpath.basename(str(s.get("name", "")).replace("\\", "/"))
        cases: list[CaseResult] = []
        for a in s.get("assertionResults") or []:
            status = a.get("status")
            if status not in ("passed", "failed"):
                continue  # pending / skipped / todo
            msgs = [strip_ansi(str(m)) for m in a.get("failureMessages") or []]
            cases.append(CaseResult(str(a.get("fullName") or a.get("title") or "?"), status, msgs))
        error = None
        if s.get("status") == "failed" and not any(c.status == "failed" for c in cases):
            error = strip_ansi(str(s.get("message") or "Test suite failed to run"))[:2000]
            cases.append(CaseResult("<suite failed to run>", "failed", [error]))
        suites.append(SuiteResult(file, error, cases))
    return RunSummary(suites)