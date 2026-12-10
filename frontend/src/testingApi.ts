import { API_URL, request } from "./api";
import type { RunEvent, RunRecord } from "./types";

export const startRun = (projectId: string, featureId: string | null) =>
  request<RunRecord>(`/api/projects/${projectId}/testing/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(featureId ? { featureId } : {}),
  });

export const getRun = (projectId: string, runId: string) =>
  request<RunRecord>(`/api/projects/${projectId}/testing/runs/${runId}`);

export const getLatestRun = (projectId: string) =>
  request<RunRecord>(`/api/projects/${projectId}/testing/latest`);

export const reportUrl = (projectId: string, runId: string) =>
  `${API_URL}/api/projects/${projectId}/testing/runs/${runId}/report.md`;

/** Opens the progress WebSocket. Returns a function that closes it. */
export function watchRun(
  projectId: string,
  runId: string,
  onEvent: (e: RunEvent) => void,
  onClose: () => void,
): () => void {
  const url = `${API_URL.replace(/^http/, "ws")}/api/projects/${projectId}/testing/runs/${runId}/ws`;
  const ws = new WebSocket(url);
  ws.onmessage = (m) => {
    try {
      onEvent(JSON.parse(m.data as string) as RunEvent);
    } catch {
      /* ignore malformed frames */
    }
  };
  ws.onclose = onClose;
  ws.onerror = () => ws.close();
  return () => {
    ws.onclose = null;
    ws.close();
  };
}