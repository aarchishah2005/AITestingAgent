import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { getProject, startFlow } from "../api";
import type { FlowName, ProjectOut } from "../types";

const LANG: Record<string, string> = { ts: "TypeScript", js: "JavaScript", mixed: "JS + TS" };

function Chips({ items }: { items: string[] }) {
  if (items.length === 0) return <span className="muted">none</span>;
  return (
    <span className="chips">
      {items.map((i) => (
        <span className="chip" key={i}>{i}</span>
      ))}
    </span>
  );
}

export default function StackPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const [project, setProject] = useState<ProjectOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<FlowName | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getProject(projectId)
      .then((p) => !cancelled && setProject(p))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "Failed to load project."));
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  async function run(flow: FlowName) {
    if (flow === "testing") {
      navigate(`/projects/${projectId}/testing`);
      return;
    }
    setBusy(flow);
    setNotice(null);
    try {
      const res = await startFlow(projectId, flow);
      setNotice(res.message);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Request failed.");
    } finally {
      setBusy(null);
    }
  }

  if (error) {
    return (
      <section className="card">
        <p className="error">{error}</p>
        <Link to="/">Upload again</Link>
      </section>
    );
  }
  if (!project) return <p className="muted">Loading…</p>;

  const stack = project.stack;
  return (
    <section className="card">
      <h1>Detected stack</h1>
      <p className="muted">
        {project.originalFilename} · {project.fileCount} files · expires{" "}
        {new Date(project.expiresAt).toLocaleTimeString()}
      </p>

      {stack && (
        <>
          <dl className="grid">
            <div><dt>Frontend</dt><dd>{stack.frontendDir ?? "—"}</dd></div>
            <div><dt>Backend</dt><dd>{stack.backendDir ?? "—"}</dd></div>
            <div><dt>Package managers</dt><dd><Chips items={stack.packageManagers} /></dd></div>
            <div><dt>Languages</dt><dd><Chips items={stack.languages.map((l) => LANG[l] ?? l)} /></dd></div>
            <div><dt>Frameworks</dt><dd><Chips items={stack.frameworks} /></dd></div>
            <div>
              <dt>Databases</dt>
              <dd><Chips items={stack.databases.map((d) => `${d.kind} (${d.driver})`)} /></dd>
            </div>
          </dl>

          {stack.modules.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Module</th><th>Role</th><th>Lang</th><th>PM</th><th>Entry files</th></tr>
                </thead>
                <tbody>
                  {stack.modules.map((m) => (
                    <tr key={m.path}>
                      <td>{m.path}</td>
                      <td>{m.role}</td>
                      <td>{LANG[m.language]}</td>
                      <td>{m.packageManager}</td>
                      <td>{m.entryFiles.join(", ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {stack.warnings.map((w) => (
            <p className="warn" key={w}>⚠ {w}</p>
          ))}
        </>
      )}

      <div className="actions">
        <button className="btn primary" disabled={busy !== null} onClick={() => navigate(`/projects/${projectId}/uml`)}>
          UML
        </button>
        <button className="btn" disabled={busy !== null} onClick={() => void run("testing")}>
          {busy === "testing" ? "Working…" : "Testing"}
        </button>
      </div>
      {notice && <p className="notice">{notice}</p>}
    </section>
  );
}