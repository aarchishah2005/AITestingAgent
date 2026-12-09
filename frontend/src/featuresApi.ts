import { request } from "./api";
import type { FeaturesResponse } from "./types";

export const startUml = (projectId: string, force = false) =>
  request<FeaturesResponse>(`/api/projects/${projectId}/uml/start${force ? "?force=true" : ""}`, {
    method: "POST",
  });

export const getFeatures = (projectId: string) =>
  request<FeaturesResponse>(`/api/projects/${projectId}/features`);