from app.agents.contract import AgentIssue, AgentResult


def test_contract_serializes_to_spec_shape():
    issue = AgentIssue(
        severity="high", file="a.js", line=3, title="t", evidence="e", suggested_fix="f"
    )
    result = AgentResult.from_issues("demo", [issue], {"checked": 1})
    data = result.model_dump(by_alias=True)
    assert set(data) == {"agent", "status", "issues", "metrics"}
    assert data["status"] == "failed"
    assert set(data["issues"][0]) == {"severity", "file", "line", "title", "evidence", "suggestedFix"}


def test_passed_and_error_statuses():
    assert AgentResult.from_issues("demo", []).status == "passed"
    assert AgentResult.error("demo", "boom").status == "error"