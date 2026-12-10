import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import MermaidView from "../components/MermaidView";
import { generateUml, requestTest, terminateProject } from "../umlApi";
import type { UmlResponse } from "../types";

type Step = "ask" | "next";

export default function FeatureUmlPage() {
  const { projectId = "", featureId = "" } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState<UmlResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [showSource, setShowSource] = useState(false);
  const [step, setStep] = useState<Step>("ask");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"test" | "terminate" | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    setActive(0);
    setStep("ask");
    setNotice(null);
    generateUml(projectId, featureId)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "UML generation failed.");
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, featureId, attempt]);

  async function onTest() {
    setBusy("test");
    try {
      const res = await requestTest(projectId, featureId);
      setNotice(res.message);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Request failed.");
    } finally {
      setBusy(null);
      setStep("next");
    }
  }

  async function onTerminate() {
    if (!window.confirm("Delete this project's workspace and finish?")) return;
    setBusy("terminate");
    try {
      await terminateProject(projectId);
      navigate("/");
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Could not terminate.");
      setBusy(null);
    }
  }

  if (error) {
    return (
      <section className="card">
        <h1>Could not generate UML</h1>
        <p className="error" role="alert">{error}</p>
        <div className="actions">
          <button className="btn primary" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
          <Link className="btn" to={`/projects/${projectId}/uml`}>Back</Link>
        </div>
      </section>
    );
  }

  if (!data) {
    return (
      <section className="card center">
        <div className="spinner" aria-label="loading" />
        <h1>Generating UML…</h1>
        <p className="muted">Building class, component and sequence diagrams.</p>
      </section>
    );
  }

  const diagram = data.diagrams[active];
  return (
    <section className="card">
      <h1>{data.featureName}</h1>
      <p>{data.overview}</p>
      {data.keyFlows.length > 0 && (
        <ul className="flows">
          {data.keyFlows.map((f) => <li key={f}>{f}</li>)}
        </ul>
      )}
      {data.warnings.map((w) => <p className="warn" key={w}>⚠ {w}</p>)}

      {data.diagrams.length === 0 ? (
        <p>No diagrams could be built for this functionality.</p>
      ) : (
        <>
          <div className="tabs" role="tablist">
            {data.diagrams.map((d, i) => (
              <button
                key={d.id}
                role="tab"
                aria-selected={i === active}
                className={`tab${i === active ? " active" : ""}`}
                onClick={() => setActive(i)}
              >
                {d.title}
              </button>
            ))}
          </div>
          <div className="diagram-box">
            <MermaidView code={diagram.mermaid} />
          </div>
          {diagram.notes.map((n) => <p className="muted" key={n}>{n}</p>)}
          <div className="actions">
            <button className="btn" onClick={() => setShowSource((s) => !s)}>
              {showSource ? "Hide" : "Show"} Mermaid source
            </button>
            <button className="btn" onClick={() => void navigator.clipboard?.writeText(diagram.mermaid)}>
              Copy source
            </button>
          </div>
          {showSource && <pre className="source">{diagram.mermaid}</pre>}
        </>
      )}

      <div className="question">
        {step === "ask" ? (
          <>
            <strong>Test this functionality?</strong>
            <div className="actions">
              <button className="btn primary" disabled={busy !== null} onClick={() => void onTest()}>
                {busy === "test" ? "Working…" : "Yes, test it"}
              </button>
              <button className="btn" disabled={busy !== null} onClick={() => setStep("next")}>No</button>
            </div>
          </>
        ) : (
          <>
            {notice && <p className="notice">{notice}</p>}
            <strong>What next?</strong>
            <div className="actions">
              <Link className="btn primary" to={`/projects/${projectId}/uml`}>UML for another functionality</Link>
              <button className="btn" disabled={busy !== null} onClick={() => void onTerminate()}>
                {busy === "terminate" ? "Working…" : "Terminate"}
              </button>
            </div>
          </>
        )}
      </div>
    </section>
  );
}