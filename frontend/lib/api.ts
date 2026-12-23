import type {
  ArtAsset,
  Health,
  Job,
  MediaAsset,
  MediaCandidate,
  Options,
  Project,
  ProjectSummary,
  Scene,
  SettingsValues,
  Timeline,
  Voice,
} from "./types";

/** Backend base URL. Set NEXT_PUBLIC_API_URL at build time, otherwise same host on port 8000. */
export function apiBase(): string {
  const env = process.env.NEXT_PUBLIC_API_URL;
  if (env) return env.replace(/\/$/, "");
  if (typeof window !== "undefined") return `${window.location.protocol}//${window.location.hostname}:8000`;
  return "http://127.0.0.1:8000";
}

/** Turn a backend-relative URL (/files/..., /api/...) into an absolute one. */
export function assetUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  if (/^https?:\/\//.test(path)) return path;
  return `${apiBase()}${path}`;
}

export class ApiError extends Error {
  status: number;
  extra?: string;
  constructor(message: string, status: number, extra?: string) {
    super(message);
    this.status = status;
    this.extra = extra;
  }
}

async function request<T>(method: string, path: string, body?: unknown, isForm = false): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}`, {
      method,
      headers: body && !isForm ? { "Content-Type": "application/json" } : undefined,
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      `Cannot reach the backend at ${apiBase()}. Is it running? Start everything with ./start.sh`,
      0,
    );
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = undefined;
  try {
    data = text ? JSON.parse(text) : undefined;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const d = data as { detail?: unknown; extra?: string } | undefined;
    const detail = typeof d?.detail === "string" ? d.detail : `Request failed (HTTP ${res.status})`;
    throw new ApiError(detail, res.status, d?.extra);
  }
  return data as T;
}

type JobResponse = { job: Job; created: boolean };

export const api = {
  health: (fresh = false) => request<Health>("GET", `/api/health${fresh ? "?fresh=true" : ""}`),
  options: () => request<Options>("GET", "/api/options"),

  listProjects: () => request<ProjectSummary[]>("GET", "/api/projects"),
  createProject: (body: Record<string, unknown>) =>
    request<{ project: Project; job: Job | null }>("POST", "/api/projects", body),
  getProject: (id: string) => request<Project>("GET", `/api/projects/${id}`),
  updateProject: (id: string, body: Record<string, unknown>) => request<Project>("PATCH", `/api/projects/${id}`, body),
  deleteProject: (id: string) => request<void>("DELETE", `/api/projects/${id}`),
  timeline: (id: string) => request<Timeline>("GET", `/api/projects/${id}/timeline`),

  generateScript: (id: string, force = true) =>
    request<JobResponse>("POST", `/api/projects/${id}/script/generate`, { force_script: force }),
  saveScript: (id: string, body: { title?: string; call_to_action?: string; scenes: { id: string; narration: string }[] }) =>
    request<Project>("PUT", `/api/projects/${id}/script`, body),
  replanScenes: (id: string) => request<JobResponse>("POST", `/api/projects/${id}/scenes/generate`),
  generateVideo: (id: string) => request<JobResponse>("POST", `/api/projects/${id}/generate`),
  render: (id: string) => request<JobResponse>("POST", `/api/projects/${id}/render`),
  generateVoice: (id: string) => request<JobResponse>("POST", `/api/projects/${id}/voice`),
  generateSubtitles: (id: string) => request<{ cues: number; srt_url: string | null }>("POST", `/api/projects/${id}/subtitles`),

  updateScene: (sceneId: string, body: Record<string, unknown>) => request<Scene>("PATCH", `/api/scenes/${sceneId}`, body),
  addScene: (projectId: string, body: { narration: string; after_scene_id?: string; title?: string }) =>
    request<Project>("POST", `/api/projects/${projectId}/scenes`, body),
  deleteScene: (sceneId: string) => request<Project>("DELETE", `/api/scenes/${sceneId}`),
  reorderScenes: (projectId: string, sceneIds: string[]) =>
    request<Project>("POST", `/api/projects/${projectId}/scenes/reorder`, { scene_ids: sceneIds }),
  regenerateScene: (sceneId: string, body: { rewrite_narration: boolean; new_media: boolean; rerender: boolean }) =>
    request<JobResponse>("POST", `/api/scenes/${sceneId}/regenerate`, body),
  sceneVoice: (sceneId: string) => request<Scene>("POST", `/api/scenes/${sceneId}/voice`),

  searchMedia: (params: { q: string; media_type: string; provider?: string; project_id?: string }) =>
    request<{ results: MediaCandidate[]; errors: string[]; providers: { name: string; images: boolean; videos: boolean }[] }>(
      "GET",
      `/api/media/search?${new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][])}`,
    ),
  selectMedia: (sceneId: string, candidate: MediaCandidate) =>
    request<Scene>("POST", `/api/scenes/${sceneId}/media/select`, { candidate }),
  uploadMedia: (sceneId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Scene>("POST", `/api/scenes/${sceneId}/media/upload`, form, true);
  },
  autoMedia: (sceneId: string) => request<JobResponse>("POST", `/api/scenes/${sceneId}/media/auto`),
  mediaHistory: (sceneId: string) => request<MediaAsset[]>("GET", `/api/scenes/${sceneId}/media/history`),
  useMedia: (sceneId: string, assetId: string) => request<Scene>("POST", `/api/scenes/${sceneId}/media/use/${assetId}`),
  usePlace: (sceneId: string) => request<Scene>("POST", `/api/scenes/${sceneId}/media/place`),

  // Animated mode: characters and places
  addArt: (projectId: string, body: { kind: "character" | "place"; name: string; look: string }) =>
    request<ArtAsset>("POST", `/api/projects/${projectId}/art`, body),
  updateArt: (assetId: string, body: { name?: string; look?: string }) => request<ArtAsset>("PATCH", `/api/art/${assetId}`, body),
  deleteArt: (assetId: string) => request<void>("DELETE", `/api/art/${assetId}`),
  redrawArt: (assetId: string) => request<JobResponse>("POST", `/api/art/${assetId}/redraw`),
  drawArt: (projectId: string) => request<JobResponse>("POST", `/api/projects/${projectId}/art/draw`),
  recast: (projectId: string) => request<JobResponse>("POST", `/api/projects/${projectId}/art/recast`),
  uploadArt: (assetId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Project>("POST", `/api/art/${assetId}/upload`, form, true);
  },

  getJob: (id: string) => request<Job>("GET", `/api/jobs/${id}`),
  cancelJob: (id: string) => request<Job>("POST", `/api/jobs/${id}/cancel`),
  retryJob: (id: string) => request<Job>("POST", `/api/jobs/${id}/retry`),

  voices: () => request<Voice[]>("GET", "/api/voices"),
  voiceCatalog: () => request<Voice[]>("GET", "/api/voices/catalog"),
  installVoice: (voice_id: string) => request<{ installed: string }>("POST", "/api/voices/install", { voice_id }),
  previewVoice: (voice_id: string, text: string, rate: number) =>
    request<{ url: string }>("POST", "/api/voices/preview", { voice_id, text, rate }),

  uploadMusic: (form: FormData) => request<{ id: string }>("POST", "/api/music/upload", form, true),

  getSettings: () =>
    request<{ values: SettingsValues; paths: Record<string, string>; env: Record<string, string | number> }>("GET", "/api/settings"),
  saveSettings: (values: SettingsValues) => request<{ values: SettingsValues }>("PUT", "/api/settings", { values }),
  testProvider: (provider: string) =>
    request<{ ok: boolean; message: string; details?: Record<string, unknown> }>("POST", `/api/settings/test/${provider}`),
};

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || Number.isNaN(seconds)) return "–";
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function formatBytes(bytes: number): string {
  if (bytes > 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes > 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export function wordCount(text: string): number {
  return (text.match(/[\p{L}\p{N}'’-]+/gu) || []).length;
}
