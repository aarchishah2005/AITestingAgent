import { useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { uploadZip } from "../api";

const MAX_MB = 50;
type Phase = "idle" | "uploading" | "analyzing";

export default function UploadPage() {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busy = phase !== "idle";

  async function start(file: File) {
    setError(null);
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setError("Please choose a .zip file.");
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`File is larger than ${MAX_MB} MB.`);
      return;
    }
    setPhase("uploading");
    setProgress(0);
    try {
      const res = await uploadZip(file, (p) => {
        setProgress(p);
        if (p >= 100) setPhase("analyzing");
      });
      navigate(`/projects/${res.projectId}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
      setPhase("idle");
    }
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file && !busy) void start(file);
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      inputRef.current?.click();
    }
  }

  return (
    <section className="card">
      <h1>Upload your web app</h1>
      <p className="muted">
        ZIP of a React / JS / TS / Vite / Node / Express project (MongoDB or MySQL optional).
        Max {MAX_MB} MB.
      </p>

      <div
        className={`dropzone${dragging ? " dragging" : ""}${busy ? " disabled" : ""}`}
        role="button"
        tabIndex={0}
        onClick={() => !busy && inputRef.current?.click()}
        onKeyDown={onKeyDown}
        onDragOver={(e) => {
          e.preventDefault();
          if (!busy) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".zip,application/zip"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void start(file);
            e.target.value = "";
          }}
        />
        {phase === "idle" && <p><strong>Drag &amp; drop</strong> a .zip here, or click to browse</p>}
        {phase === "uploading" && <p>Uploading… {progress}%</p>}
        {phase === "analyzing" && <p>Analyzing project…</p>}
        {busy && (
          <div className="progress" aria-label="upload progress">
            <div className="bar" style={{ width: `${phase === "analyzing" ? 100 : progress}%` }} />
          </div>
        )}
      </div>

      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}