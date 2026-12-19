"use client";

import { createContext, useContext } from "react";
import type { Job, Project } from "@/lib/types";

export interface ProjectContextValue {
  project: Project;
  refresh: () => Promise<Project | undefined>;
  setProject: (p: Project) => void;
  /** live job (from SSE) if one is running for this project */
  liveJob: Job | null;
  workers: number | null;
  /** start a job and switch the UI into "watching" mode */
  trackJob: (job: Job) => void;
}

export const ProjectContext = createContext<ProjectContextValue | null>(null);

export function useProject(): ProjectContextValue {
  const ctx = useContext(ProjectContext);
  if (!ctx) throw new Error("useProject must be used inside a project page");
  return ctx;
}
