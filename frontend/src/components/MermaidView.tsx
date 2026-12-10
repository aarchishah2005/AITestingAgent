import mermaid from "mermaid";
import { useEffect, useId, useRef, useState } from "react";

let initialized = false;
function init() {
  if (!initialized) {
    mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "default" });
    initialized = true;
  }
}

export default function MermaidView({ code }: { code: string }) {
  const baseId = useId().replace(/[^a-zA-Z0-9]/g, "");
  const counter = useRef(0);
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    init();
    setError(null);
    counter.current += 1;
    mermaid
      .render(`m${baseId}x${counter.current}`, code)
      .then(({ svg }) => {
        if (!cancelled && host.current) host.current.innerHTML = svg;
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not render this diagram.");
      });
    return () => {
      cancelled = true;
    };
  }, [code, baseId]);

  if (error) {
    return (
      <div>
        <p className="error">Diagram could not be rendered: {error}</p>
        <pre className="source">{code}</pre>
      </div>
    );
  }
  return <div className="diagram" ref={host} />;
}