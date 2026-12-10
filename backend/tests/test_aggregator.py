from app.agents.contract import AgentIssue, AgentResult
from app.models.run import AgentProgress, RunRecord
from app.services.testing import aggregate, to_markdown


def issue(sev, file, line, title):
    return AgentIssue(severity=sev, file=file, line=line, title=title, evidence=f"ev {sev}", suggested_fix="fix it")


def test_dedupe_rank_verdict_and_notes():
    results = [
        AgentResult.from_issues("a", [issue("medium", "x.js", 1, "Dup problem")]),
        AgentResult.from_issues("b", [issue("high", "x.js", 1, "dup  PROBLEM"), issue("low", "y.js", 2, "Other")]),
        AgentResult.error("c", "boom"),
    ]
    progress = [AgentProgress(name="d", state="skipped", reason="Needs vue")]
    report = aggregate(results, progress)

    assert [b.title for b in report.items] == ["dup  PROBLEM", "Other"]
    first = report.items[0]
    assert first.severity == "high" and first.agents == ["a", "b"] and first.occurrences == 2
    s = report.summary
    assert s.verdict == "fail" and s.total_issues == 2
    assert s.by_severity == {"critical": 0, "high": 1, "medium": 0, "low": 1}
    assert s.by_agent == {"a": 1, "b": 2, "c": 0}
    assert (s.agents_run, s.agents_skipped, s.agents_errored) == (3, 1, 1)
    assert any("c could not complete" in n for n in report.notes) and any("d was skipped" in n for n in report.notes)


def test_verdicts():
    assert aggregate([AgentResult.from_issues("a", [])], []).summary.verdict == "pass"
    assert aggregate([AgentResult.error("a", "x")], []).summary.verdict == "error"
    assert aggregate([], []).summary.verdict == "error"


def test_markdown():
    report = aggregate([AgentResult.from_issues("a", [issue("critical", "x.js", 7, "Secret\nleaked")])], [])
    md = to_markdown(RunRecord(run_id="r", project_id="p", feature_name="Users", report=report))
    assert md.startswith("# Bug & Fix report") and "Scope: Users" in md
    assert "[CRITICAL] Secret leaked" in md and "`x.js:7`" in md and "Suggested fix: fix it" in md
    assert "not ready" in to_markdown(RunRecord(run_id="r", project_id="p"))