import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "../api";
import { getLatestRun, getRun, reportUrl, startRun, watchRun } from "../testingApi";
import { terminateProject } from "../umlApi";
import type { RunEvent, RunRecord } from "../types";

const finished = (r: RunRecord) => r.status === "completed" || r.status === "failed";

export default function TestingPage() {
  const { projectId = "" } = useParams();
  const [params] = useSearchParams();
  const featureId = params.get("feature");
  const navigate = useNavigate();
  const [run, setRun] = useState<RunRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [terminating, setTerminating] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let stop = () => {};
    let timer: number | undefined;
    setRun(null);
    setError(null);

    const poll = (id: string) => {
      timer = window.setTimeout(async () => {
        try {
          const r = await getRun(projectId, id);
          if (cancelled) return;
          setRun(r);
          if (!finished(r)) poll(id);
        } catch (e) {
          if (!cancelled) setError(e instanceof Error ? e.message : "Lost connection to the run.");
        }
      }, 1500);
    };

    const apply = (ev: RunEvent) => {
      if (cancelled) return;
      if (ev.type === "snapshot" || ev.type === "done") setRun(ev.run);
      else if (ev.type === "status") setRun((r) => (r ? { ...r, status: ev.status, agents: ev.agents } : r));
      else if (ev.type === "agent")
        setRun((r) => (r ? { ...r, agents: r.agents.map((a) => (a.name === ev.agent.name ? ev.agent : a)) } : r));
    };

    startRun(projectId, featureId)
      .catch((e: unknown) =>
        e instanceof ApiError && e.status === 409 && e.message.includes("already running")
          ? getLatestRun(projectId)
          : Promise.reject(e),
      )
      .then((r) => {
        if (cancelled) return;
        setRun(r);
        if (!finished(r)) {
          stop = watchRun(projectId, r.runId, apply, () => {
            if (!cancelled) poll(r.runId); // WebSocket closed: confirm the final state over HTTP
          });
        }
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not start the test run.");
      });

    return () => {
      cancelled = true;
      stop();
      window.clearTimeout(timer);
    };
  }, [projectId, featureId, attempt]);

  async function onTerminate() {
    if (!window.confirm("Delete this project's workspace and finish?")) return;
    setTerminating(true);
    try {
      await terminateProject(projectId);
      navigate("/");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not terminate.");
      setTerminating(false);
    }
  }

  if (error) {
    return (
      <section className="card">
        <h1>Testing failed to start</h1>
        <p className="error" role="alert">{error}</p>
        <div className="actions">
          <button className="btn primary" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
          <Link className="btn" to={`/projects/${projectId}`}>Back</Link>
        </div>
      </section>
    );
  }
  if (!run) {
    return (
      <section className="card center">
        <div className="spinner" aria-label="loading" />
        <h1>Starting test run…</h1>
      </section>
    );
  }

  const report = run.report;
  return (
    <section className="card">
      <h1>{run.status === "completed" ? "Test report" : run.status === "failed" ? "Test run failed" : "Testing…"}</h1>
      <p className="muted">
        {run.featureName ? `Functionality: ${run.featureName}` : "Whole project"}
        {run.scopeFileCount !== null ? ` · ${run.scopeFileCount} files` : ""}
      </p>

      <ul className="agent-list">
        {run.agents.map((a) => (
          <li key={a.name} className="agent-row">
            <span className="agent-name">{a.name}</span>
            <span className={`state state-${a.state}`}>{a.state}</span>
            {a.state !== "pending" && a.state !== "running" && a.state !== "skipped" && (
              <span className="muted">{a.issueCount} issue(s)</span>
            )}
            {a.reason && <span className="muted">{a.reason}</span>}
          </li>
        ))}
      </ul>
      {run.error && <p className="error">{run.error}</p>}

      {report && (
        <>
          <p className={`verdict verdict-${report.summary.verdict}`}>
            {report.summary.verdict.toUpperCase()}: {report.summary.headline}
          </p>
          {report.notes.map((n) => <p className="muted" key={n}>ℹ {n}</p>)}
          {report.items.length > 0 && (
            <div className="table-wrap">
              <table className="bugs">
                <thead>
                  <tr><th>Severity</th><th>Where</th><th>Bug</th><th>Fix</th></tr>
                </thead>
                <tbody>
                  {report.items.map((b) => (
                    <tr key={b.id}>
                      <td><span className={`sev sev-${b.severity}`}>{b.severity}</span></td>
                      <td><code>{b.file}:{b.line}</code><br /><span className="muted">{b.agents.join(", ")}</span></td>
                      <td><strong>{b.title}</strong><br /><span className="muted">{b.evidence}</span></td>
                      <td>{b.suggestedFix}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p><a href={reportUrl(projectId, run.runId)} target="_blank" rel="noreferrer">Download report (.md)</a></p>

          <div className="question">
            <strong>What next?</strong>
            <div className="actions">
              <Link className="btn primary" to={`/projects/${projectId}/uml`}>UML for another functionality</Link>
              <button className="btn" disabled={terminating} onClick={() => void onTerminate()}>
                {terminating ? "Working…" : "Terminate"}
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  );
}