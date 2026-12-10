import { request } from "./api";
import type { FlowResponse, TerminateResponse, UmlResponse } from "./types";

export const generateUml = (projectId: string, featureId: string, force = false) =>
  request<UmlResponse>(
    `/api/projects/${projectId}/features/${featureId}/uml${force ? "?force=true" : ""}`,
    { method: "POST" },
  );

export const requestTest = (projectId: string, featureId: string) =>
  request<FlowResponse>(`/api/projects/${projectId}/features/${featureId}/test`, { method: "POST" });

export const terminateProject = (projectId: string) =>
  request<TerminateResponse>(`/api/projects/${projectId}/terminate`, { method: "POST" });