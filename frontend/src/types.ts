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