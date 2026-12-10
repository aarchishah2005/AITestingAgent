export type Role = "frontend" | "backend" | "fullstack" | "unknown";

export interface DatabaseUsage {
  kind: "mongodb" | "mysql";
  driver: string;
  moduleDir: string;
}

export interface ModuleProfile {
  path: string;
  name: string | null;
  role: Role;
  packageManager: string;
  language: "ts" | "js" | "mixed";
  frameworks: string[];
  databases: DatabaseUsage[];
  entryFiles: string[];
  scripts: Record<string, string>;
  testTools: string[];
  dependencies: string[];
  tsFileCount: number;
  jsFileCount: number;
}

export interface StackProfile {
  rootDir: string;
  frontendDir: string | null;
  backendDir: string | null;
  isMonorepo: boolean;
  modules: ModuleProfile[];
  packageManagers: string[];
  languages: string[];
  frameworks: string[];
  databases: DatabaseUsage[];
  fileStats: { totalFiles: number; byExtension: Record<string, number> };
  warnings: string[];
}

export interface ProjectOut {
  projectId: string;
  status: "ready" | "expired" | "failed";
  originalFilename: string;
  fileCount: number;
  totalBytes: number;
  createdAt: string;
  expiresAt: string;
  stack: StackProfile | null;
}

export interface UploadResponse {
  projectId: string;
  sessionId: string;
  status: string;
  fileCount: number;
  expiresAt: string;
}

export type FlowName = "uml" | "testing";

export interface FlowResponse {
  projectId: string;
  flow: FlowName;
  status: string;
  message: string;
}
// Level 3 
export interface FeatureRoute {
  method: string;
  path: string;
  file: string;
  line: number;
  handler: string | null;
}

export interface Feature {
  id: string;
  name: string;
  description: string;
  files: string[];
  routes: FeatureRoute[];
  models: string[];
  components: string[];
  hooks: string[];
  fileCount: number;
  source: "llm" | "heuristic";
  clusterIds: string[];
}

export interface SharedCode {
  files: string[];
  routes: FeatureRoute[];
  note: string;
}

export interface FeaturesResponse {
  projectId: string;
  fingerprint: string;
  features: Feature[];
  shared: SharedCode;
  source: "llm" | "heuristic";
  model: string | null;
  cached: boolean;
  warnings: string[];
  generatedAt: string;
}

export interface Diagram {
  id: string;
  title: string;
  type: "class" | "flowchart" | "sequence";
  mermaid: string;
  notes: string[];
}

export interface UmlResponse {
  projectId: string;
  featureId: string;
  featureName: string;
  fingerprint: string;
  overview: string;
  keyFlows: string[];
  diagrams: Diagram[];
  source: "llm" | "heuristic";
  model: string | null;
  cached: boolean;
  warnings: string[];
  generatedAt: string;
}

export interface TerminateResponse {
  projectId: string;
  status: string;
}

export type AgentState = "pending" | "running" | "passed" | "failed" | "error" | "skipped";
export type Severity = "low" | "medium" | "high" | "critical";

export interface AgentProgress {
  name: string;
  state: AgentState;
  reason: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  issueCount: number;
}

export interface BugFix {
  id: string;
  severity: Severity;
  file: string;
  line: number;
  title: string;
  evidence: string;
  suggestedFix: string;
  agents: string[];
  occurrences: number;
}

export interface ReportSummary {
  verdict: "pass" | "fail" | "error";
  headline: string;
  totalIssues: number;
  bySeverity: Record<string, number>;
  byAgent: Record<string, number>;
  agentsRun: number;
  agentsSkipped: number;
  agentsErrored: number;
}

export interface Report {
  summary: ReportSummary;
  items: BugFix[];
  notes: string[];
}

export interface RunRecord {
  runId: string;
  projectId: string;
  featureId: string | null;
  featureName: string | null;
  scopeFileCount: number | null;
  status: "queued" | "running" | "completed" | "failed";
  agents: AgentProgress[];
  report: Report | null;
  error: string | null;
  createdAt: string;
  finishedAt: string | null;
}

export type RunEvent =
  | { type: "snapshot" | "done"; run: RunRecord }
  | { type: "status"; status: RunRecord["status"]; agents: AgentProgress[] }
  | { type: "agent"; agent: AgentProgress }
  | { type: "error"; message: string };