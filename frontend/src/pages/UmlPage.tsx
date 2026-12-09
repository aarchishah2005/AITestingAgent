import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { startUml } from "../featuresApi";
import type { Feature, FeaturesResponse } from "../types";

export default function UmlPage() {
  const { projectId = "" } = useParams();
  const [data, setData] = useState<FeaturesResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Feature | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    setSelected(null);
    startUml(projectId)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Feature detection failed.");
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, attempt]);

  if (error) {
    return (
      <section className="card">
        <h1>Could not detect features</h1>
        <p className="error" role="alert">{error}</p>
        <div className="actions">
          <button className="btn primary" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
          <Link className="btn" to={`/projects/${projectId}`}>Back</Link>
        </div>
      </section>
    );
  }

  if (!data) {
    return (
      <section className="card center">
        <div className="spinner" aria-label="loading" />
        <h1>Detecting functionalities…</h1>
        <p className="muted">Parsing the code and grouping it into features. This can take a few seconds.</p>
      </section>
    );
  }

  return (
    <section className="card">
      <h1>Pick a functionality</h1>
      <p className="muted">
        {data.features.length} feature{data.features.length === 1 ? "" : "s"} detected
        {data.source === "llm" ? ` with ${data.model ?? "Gemini"}` : " (heuristic grouping)"}.
        Hover a button for its description.
      </p>

      {data.warnings.map((w) => (
        <p className="warn" key={w}>⚠ {w}</p>
      ))}

      {data.features.length === 0 ? (
        <p>No functionalities were found in this project.</p>
      ) : (
        <div className="features">
          {data.features.map((f) => (
            <button
              key={f.id}
              className={`feature${selected?.id === f.id ? " active" : ""}`}
              title={f.description}
              aria-label={`${f.name}: ${f.description}`}
              onClick={() => setSelected(f)}
            >
              <span className="feature-name">{f.name}</span>
              <span className="badge">{f.fileCount} files</span>
            </button>
          ))}
        </div>
      )}

      {selected && (
        <div className="notice">
          <strong>{selected.name}</strong>: {selected.description}
          <br />
          <span className="muted">
            {selected.routes.length} routes · {selected.models.length} models · {selected.components.length} components.
            UML generation arrives in Week 4.
          </span>
        </div>
      )}

      {data.shared.files.length > 0 && (
        <p className="muted">{data.shared.files.length} shared/utility files are not listed as features.</p>
      )}

      <div className="actions">
        <Link className="btn" to={`/projects/${projectId}`}>Back</Link>
      </div>
    </section>
  );
}