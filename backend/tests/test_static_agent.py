import asyncio
import json

from app.agents.static import StaticAnalysisAgent
from tests.agent_fakes import FakeSandbox, cmd_name, make_ctx, result, step
from tests.recorded import EMPTY_AUDIT_JSON, ESLINT_JSON, NPM_AUDIT_JSON, TSC_OUT

TREE = {
    "frontend/package.json": json.dumps({"dependencies": {"react": "18", "lodash": "4"}}),
    "frontend/tsconfig.json": "{}",
    "frontend/src/App.jsx": "export default function App() { return null }",
    "backend/package.json": json.dumps({"dependencies": {"express": "4"}}),
    "backend/server.js": "const express = require('express');",
    "backend/config.js": 'module.exports = { awsKey: "AKIAIOSFODNN7EXAMPLE" };',
}


def handler(i, cmds, kw):
    steps = []
    for c in cmds:
        n = cmd_name(c)
        if n.startswith("eslint"):
            out = ESLINT_JSON
        elif n.startswith("tsc"):
            out = TSC_OUT
        elif n == "audit:frontend":
            out = NPM_AUDIT_JSON
        else:
            out = EMPTY_AUDIT_JSON
        steps.append(step(n, out))
    return result(steps)


def run(ctx):
    return asyncio.run(StaticAnalysisAgent().safe_run(ctx))


def test_full_run_merges_all_tools(tmp_path, write_tree):
    sandbox = FakeSandbox(handler)
    res = run(make_ctx(tmp_path, TREE, write_tree, sandbox=sandbox))
    got = {(i.file, i.title.split(":")[0]) for i in res.issues}
    assert ("frontend/src/App.jsx", "ESLint no-undef") in got
    assert ("frontend/src/App.tsx", "TypeScript TS2322") in got
    assert ("frontend/package.json", "Vulnerable dependency") in got
    assert ("backend/config.js", "Possible hard-coded secret") in got
    assert all(".uml-" not in i.file for i in res.issues)
    assert res.status == "failed" and res.issues[0].severity == "critical"
    assert res.metrics["audit"] == "ran" and res.metrics["issues_by_tool"]["eslint"] >= 3
    assert [cmd_name(c) for c in sandbox.calls[0]["commands"]] == ["eslint:backend", "eslint:frontend", "tsc:frontend"]
    assert sandbox.calls[0]["install"] is True and sandbox.calls[0]["install_dirs"] == ["backend", "frontend"]
    audit = sandbox.calls[1]
    assert audit["network"] is True and audit["install"] is False and audit["files_scope"] == []


def test_scope_files_limit_commands_and_issues(tmp_path, write_tree):
    sandbox = FakeSandbox(handler)
    res = run(make_ctx(tmp_path, TREE, write_tree, sandbox=sandbox, scope=["backend/server.js"]))
    assert [cmd_name(c) for c in sandbox.calls[0]["commands"]] == ["eslint:backend"]
    assert {i.file for i in res.issues} == {"backend/server.js"}  # parse error only; secrets file is out of scope
    assert [cmd_name(c) for c in sandbox.calls[1]["commands"]] == ["audit:backend"]


def test_install_failure_falls_back_to_no_install_run(tmp_path, write_tree):
    def h(i, cmds, kw):
        if i == 0:
            return result([step("install:frontend", stderr="ERESOLVE", exit_code=1, phase="install")], "install_failed")
        return handler(i, cmds, kw)

    sandbox = FakeSandbox(h)
    res = run(make_ctx(tmp_path, TREE, write_tree, sandbox=sandbox))
    assert res.metrics["install_failed"] is True
    assert [c["install"] for c in sandbox.calls[:2]] == [True, False]
    assert any("could not be installed" in i.title for i in res.issues)
    assert any(i.title.startswith("ESLint no-undef") for i in res.issues)


def test_audit_skipped_when_network_disabled(tmp_path, write_tree):
    sandbox = FakeSandbox(handler)
    res = run(make_ctx(tmp_path, TREE, write_tree, sandbox=sandbox, sandbox_allow_install_network=False))
    assert len(sandbox.calls) == 1 and res.metrics["audit"].startswith("skipped")


def test_low_only_findings_do_not_fail(tmp_path, write_tree):
    tree = {"package.json": json.dumps({"dependencies": {"express": "4"}}), "a.js": "const a = 1;"}
    res = run(make_ctx(tmp_path, tree, write_tree, sandbox=FakeSandbox(lambda i, c, k: result([step(cmd_name(x), "[]") for x in c]))))
    assert res.status == "passed" and res.issues == []