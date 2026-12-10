"""Merge agent results into one Bug & Fix report: dedupe, rank, verdict, markdown export."""

import hashlib

from app.agents.contract import AgentIssue, AgentResult
from app.models.run import AgentProgress, BugFix, Report, ReportSummary, RunRecord

RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _bug_id(file: str, line: int, title: str) -> str:
    return hashlib.sha1(f"{file}:{line}:{title.lower()}".encode()).hexdigest()[:10]


def aggregate(results: list[AgentResult], progress: list[AgentProgress]) -> Report:
    merged: dict[tuple[str, int, str], tuple[AgentIssue, list[str], int]] = {}
    for res in results:
        for issue in res.issues:
            key = (issue.file, issue.line, " ".join(issue.title.lower().split()))
            if key not in merged:
                merged[key] = (issue, [res.agent], 1)
                continue
            best, agents, count = merged[key]
            if RANK[issue.severity] < RANK[best.severity]:
                best = issue
            if res.agent not in agents:
                agents = [*agents, res.agent]
            merged[key] = (best, agents, count + 1)

    items = [
        BugFix(
            id=_bug_id(i.file, i.line, i.title), severity=i.severity, file=i.file, line=i.line, title=i.title,
            evidence=i.evidence, suggested_fix=i.suggested_fix, agents=sorted(agents), occurrences=count,
        )
        for i, agents, count in merged.values()
    ]
    items.sort(key=lambda b: (RANK[b.severity], b.file, b.line, b.title))

    by_severity = {s: sum(1 for b in items if b.severity == s) for s in RANK}
    by_agent = {r.agent: len(r.issues) for r in results}
    errored = [r for r in results if r.status == "error"]
    skipped = [p for p in progress if p.state == "skipped"]

    if any(r.status == "failed" for r in results):
        verdict = "fail"
        headline = (
            f"{len(items)} issue(s): {by_severity['critical']} critical, {by_severity['high']} high, "
            f"{by_severity['medium']} medium, {by_severity['low']} low."
        )
    elif any(r.status == "passed" for r in results):
        verdict, headline = "pass", "No blocking issues found."
    else:
        verdict, headline = "error", "No agent could complete; see notes."

    notes = [f"{r.agent} could not complete: {str(r.metrics.get('error', 'unknown error'))[:200]}" for r in errored]
    notes += [f"{p.name} was skipped: {p.reason}" for p in skipped]
    summary = ReportSummary(
        verdict=verdict, headline=headline, total_issues=len(items), by_severity=by_severity,  # type: ignore[arg-type]
        by_agent=by_agent, agents_run=len(results), agents_skipped=len(skipped), agents_errored=len(errored),
    )
    return Report(summary=summary, items=items, notes=notes)


def _one_line(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def to_markdown(run: RunRecord) -> str:
    if run.report is None:
        return "# Bug & Fix report\n\nReport not ready.\n"
    s = run.report.summary
    lines = [
        "# Bug & Fix report", "",
        f"- Scope: {run.feature_name or 'Whole project'}",
        f"- Verdict: {s.verdict.upper()}",
        f"- {s.headline}", "",
    ]
    for n, b in enumerate(run.report.items, start=1):
        lines += [
            f"## {n}. [{b.severity.upper()}] {_one_line(b.title, 200)}",
            f"- Location: `{b.file}:{b.line}`",
            f"- Found by: {', '.join(b.agents)}",
            f"- Evidence: {_one_line(b.evidence, 500)}",
            f"- Suggested fix: {_one_line(b.suggested_fix, 500)}", "",
        ]
    if run.report.notes:
        lines += ["## Notes", *[f"- {n}" for n in run.report.notes], ""]
    return "\n".join(lines)