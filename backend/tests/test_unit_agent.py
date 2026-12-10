import asyncio
import json

from app.agents.parsers import CaseResult
from app.agents.schemas import FailureVerdict
from app.agents.unit_test import UnitTestAgent, match_verdict, validate_generated
from tests.agent_fakes import FakeSandbox, cmd_name, jest_json, make_ctx, make_llm, result, step

USER_SVC = "function add(a, b) { return a + b; }\nfunction parseId(id) { return Number(id); }\nmodule.exports = { add, parseId };\n"
ORDER_SVC = "async function total(items) {\n  return items.reduce((s, i) => s + i.price);\n}\nmodule.exports = { total };\n"
TREE = {
    "backend/package.json": json.dumps({"dependencies": {"express": "4"}, "devDependencies": {"jest": "29"}}),
    "backend/services/userService.js": USER_SVC,
    "backend/services/orderService.js": ORDER_SVC,
}
SCOPE = ["backend/services/userService.js", "backend/services/orderService.js"]
USER_TEST = (
    "const { add, parseId } = require('../services/userService');\n"
    "test('add sums', () => { expect(add(1, 2)).toBe(3); });\n"
    "test('parseId rejects bad id', () => { expect(() => parseId('x')).toThrow(); });\n"
)
ORDER_TEST = "const { total } = require('../services/orderService');\ntest('total handles empty list', async () => { expect(await total([])).toBe(0); });\n"
FIXED_USER_TEST = USER_TEST.replace("expect(() => parseId('x')).toThrow()", "expect(parseId('x')).toBeNaN()")


def llm_fn(prompt: str) -> str:
    if "Some generated tests failed" in prompt:
        if "services/userService.js" in prompt.split("SOURCE:")[0]:
            return json.dumps({
                "verdicts": [{"test_name": "parseId rejects bad id", "verdict": "bad_test", "reason": "Number() returns NaN, it does not throw",
                              "severity": "low", "line": 0, "suggested_fix": ""}],
                "fixed_test_code": FIXED_USER_TEST,
            })
        return json.dumps({
            "verdicts": [{"test_name": "total handles empty list", "verdict": "app_bug", "reason": "total() throws on an empty list",
                          "severity": "high", "line": 2, "suggested_fix": "Pass 0 as the initial value to reduce()."}],
            "fixed_test_code": "",
        })
    code = USER_TEST if "backend/services/userService.js (" in prompt else ORDER_TEST
    return json.dumps({"tests": [{"file_path": "../../etc/evil.test.js", "code": code, "covers": ["add"]}]})


def sandbox_handler(i, cmds, kw):
    names = [cmd_name(c) for c in cmds]
    steps = [step(n) for n in names[:-1]]
    if i == 0:
        out = jest_json({
            "services_userService.test.js": [("add sums", "passed", ""), ("parseId rejects bad id", "failed", "Expected to throw")],
            "services_orderService.test.js": [("total handles empty list", "failed", "TypeError: Reduce of empty array with no initial value")],
        })
    else:
        out = jest_json({"services_userService.test.js": [("add sums", "passed", ""), ("parseId rejects bad id", "passed", "")]})
    return result([*steps, step("run", out)])


def snapshot(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_generate_run_classify_retry_and_only_app_bugs_reported(tmp_path, write_tree):
    llm, backend = make_llm(llm_fn)
    sandbox = FakeSandbox(sandbox_handler)
    ctx = make_ctx(tmp_path, TREE, write_tree, sandbox=sandbox, llm=llm, scope=SCOPE)
    before = snapshot(tmp_path)

    res = asyncio.run(UnitTestAgent().safe_run(ctx))

    assert res.status == "failed" and len(res.issues) == 1
    issue = res.issues[0]
    assert (issue.file, issue.line, issue.severity) == ("backend/services/orderService.js", 2, "high")
    assert "Reduce of empty array" in issue.evidence and "initial value" in issue.suggested_fix
    m = res.metrics
    assert (m["tests_total"], m["tests_passed"], m["tests_failed"]) == (3, 1, 2)
    assert (m["app_bugs"], m["bad_tests_flagged"], m["still_failing_after_retry"], m["unclassified"]) == (1, 1, 0, 0)
    assert m["modules"] == [{"path": "backend", "framework": "jest", "environment": "node"}]

    first, retry = sandbox.calls
    assert [cmd_name(c) for c in first["commands"]] == ["write:config", "write:0", "write:1", "run"]
    assert [cmd_name(c) for c in retry["commands"]] == ["write:config", "write:0", "run"]  # only the fixed test file
    assert first["network"] is False and first["install"] is True and first["install_dirs"] == ["backend"]
    write_script = first["commands"][1].command[2]
    assert "__uml_tests__/services_userService.test.js" in write_script and "evil" not in write_script
    assert snapshot(tmp_path) == before  # nothing written into the user's workspace


def test_tests_without_required_mocks_are_rejected(tmp_path, write_tree):
    tree = {
        "backend/package.json": json.dumps({"dependencies": {"express": "4", "mongoose": "8"}}),
        "backend/models/Account.js": "const mongoose = require('mongoose');\nconst s = new mongoose.Schema({ name: String });\nmodule.exports = mongoose.model('Account', s);\n",
        "backend/services/accountService.js": "const Account = require('../models/Account');\nasync function find(id) { return Account.findById(id); }\nmodule.exports = { find };\n",
    }
    unmocked = json.dumps({"tests": [{"file_path": "x", "code": "test('find', () => { expect(1).toBe(1); });", "covers": []}]})
    llm, backend = make_llm(lambda p: unmocked)
    sandbox = FakeSandbox(sandbox_handler)
    ctx = make_ctx(tmp_path, tree, write_tree, sandbox=sandbox, llm=llm, scope=["backend/services/accountService.js"])

    res = asyncio.run(UnitTestAgent().safe_run(ctx))

    assert sandbox.calls == [] and res.status == "passed"
    assert "mock" in res.metrics["skipped"][0]["reason"]
    assert len(backend.prompts) == 2 and "rejected" in backend.prompts[1]  # exactly one repair attempt


def test_runner_failure_becomes_error_status(tmp_path, write_tree):
    llm, _ = make_llm(llm_fn)
    sandbox = FakeSandbox(lambda i, cmds, kw: result([step(cmd_name(c)) for c in cmds[:-1]] + [step("run", "<<UML_RUNNER_OUTPUT>>\nSyntaxError in config")]))
    ctx = make_ctx(tmp_path, TREE, write_tree, sandbox=sandbox, llm=llm, scope=SCOPE)
    res = asyncio.run(UnitTestAgent().safe_run(ctx))
    assert res.status == "error" and "SyntaxError in config" in res.metrics["error"]


def test_without_llm_returns_error(tmp_path, write_tree):
    res = asyncio.run(UnitTestAgent().safe_run(make_ctx(tmp_path, TREE, write_tree, scope=SCOPE)))
    assert res.status == "error"


def test_verdict_matching_and_validation(tmp_path, write_tree):
    vs = [FailureVerdict(test_name="Foo bar works", verdict="app_bug", reason="r", severity="low", line=0, suggested_fix="")]
    assert match_verdict(vs, "Foo bar works") is vs[0]
    assert match_verdict(vs, "foo bar works") is vs[0]
    assert match_verdict(vs, "unrelated") is None
    assert CaseResult("x", "failed").messages == []
    ctx = make_ctx(tmp_path, TREE, write_tree, scope=SCOPE)
    from app.agents.unit_targets import select_targets

    target = select_targets(ctx)[0]
    assert validate_generated("", target, ctx.code_map) == "the test file is empty"
    assert "no tests" in validate_generated("const a = 1;", target, ctx.code_map)
    assert "spawn" in validate_generated("test('x', () => { require('child_process'); });", target, ctx.code_map)
    assert validate_generated("test('x', () => {});", target, ctx.code_map) is None