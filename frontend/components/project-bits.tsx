"use client";

import clsx from "clsx";
import { CheckCircle2, Circle, Film, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { assetUrl, formatDuration, timeAgo } from "@/lib/api";
import type { Job, ProjectSummary } from "@/lib/types";
import { Badge, ProgressBar } from "./ui";

export const STATUS_LABEL: Record<string, { label: string; tone: "neutral" | "success" | "warning" | "danger" | "info" | "brand" }> = {
  draft: { label: "Draft", tone: "neutral" },
  scripting: { label: "Writing", tone: "info" },
  ready: { label: "Ready to render", tone: "brand" },
  rendering: { label: "Rendering", tone: "info" },
  completed: { label: "Completed", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS_LABEL[status] ?? { label: status, tone: "neutral" as const };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export function isActive(job: Job | null | undefined): boolean {
  return !!job && (job.status === "pending" || job.status === "processing");
}

export function aspectClass(aspect: string): string {
  return aspect === "9:16" ? "aspect-[9/16]" : aspect === "1:1" ? "aspect-square" : "aspect-video";
}

export function ProjectCard({ project }: { project: ProjectSummary }) {
  const active = isActive(project.job);
  const href = active ? `/projects/${project.id}/progress` : project.latest_render ? `/projects/${project.id}/preview` : `/projects/${project.id}/scenes`;
  return (
    <Link href={href} className="group overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/60 transition-colors hover:border-zinc-600">
      <div className="relative aspect-video overflow-hidden bg-zinc-950">
        {project.thumbnail_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={assetUrl(project.thumbnail_url)} alt="" className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105" />
        ) : (
          <div className="flex h-full items-center justify-center text-zinc-700">
            <Film className="h-10 w-10" />
          </div>
        )}
        <div className="absolute left-2 top-2 flex gap-1">
          {project.video_mode === "animated" && <Badge tone="brand" className="bg-black/60 backdrop-blur">Animated</Badge>}
          <Badge className="bg-black/60 backdrop-blur">{project.aspect_ratio}</Badge>
          <Badge className="bg-black/60 backdrop-blur">{project.duration_target === 120 ? "2 min" : "1 min"}</Badge>
        </div>
        {project.latest_render && (
          <span className="absolute bottom-2 right-2 rounded bg-black/70 px-1.5 py-0.5 text-[11px] font-medium text-white">
            {formatDuration(project.latest_render.duration)}
          </span>
        )}
      </div>
      <div className="p-3.5">
        <div className="flex items-start justify-between gap-2">
          <h3 className="line-clamp-2 text-sm font-medium text-zinc-100">{project.title}</h3>
          <StatusBadge status={project.status} />
        </div>
        {active && project.job ? (
          <div className="mt-3">
            <ProgressBar value={project.job.progress} />
            <p className="mt-1.5 truncate text-xs text-zinc-400">{project.job.message}</p>
          </div>
        ) : (
          <p className="mt-1 text-xs text-zinc-500">
            {project.scene_count} scenes · {project.style} · {timeAgo(project.updated_at)}
          </p>
        )}
      </div>
    </Link>
  );
}

const STAGES: Record<string, { key: string; label: string }[]> = {
  prepare: [
    { key: "script", label: "Write script" },
    { key: "scenes", label: "Plan scenes" },
    { key: "media", label: "Find stock media" },
  ],
  full: [
    { key: "script", label: "Write script" },
    { key: "scenes", label: "Plan scenes" },
    { key: "media", label: "Find stock media" },
    { key: "voice", label: "Voice-over & captions" },
    { key: "fit", label: "Fit duration" },
    { key: "render", label: "Render video" },
  ],
  render: [
    { key: "media", label: "Check media" },
    { key: "voice", label: "Voice-over & captions" },
    { key: "fit", label: "Fit duration" },
    { key: "render", label: "Render video" },
  ],
  voice: [{ key: "voice", label: "Voice-over & captions" }],
  regenerate_scene: [
    { key: "scene", label: "Re-plan scene" },
    { key: "media", label: "Find new media" },
    { key: "voice", label: "Voice-over" },
    { key: "render", label: "Render video" },
  ],
  scene_media: [{ key: "media", label: "Find new media" }],
  art: [{ key: "art", label: "Draw characters & places" }],
};

/** Animated videos direct and draw instead of searching stock media (see animated_plan in orchestrator.py). */
const ANIMATED_MEDIA: Record<string, { key: string; label: string }[]> = {
  prepare: [{ key: "direct", label: "Cast & direct scenes" }, { key: "art", label: "Draw characters & places" }],
  full: [{ key: "direct", label: "Cast & direct scenes" }, { key: "art", label: "Draw characters & places" }],
  render: [{ key: "art", label: "Check art" }],
  regenerate_scene: [{ key: "art", label: "Re-direct & draw" }],
};

export function jobStages(job: Job, animated = false) {
  let type = job.job_type;
  if (type === "prepare" && job.stage_log.some((e) => ["voice", "render"].includes(e.stage))) type = "full";
  let plan = STAGES[type] ?? [];
  if (animated && ANIMATED_MEDIA[type]) plan = plan.flatMap((s) => (s.key === "media" ? ANIMATED_MEDIA[type] : [s]));
  const seen = new Set(job.stage_log.map((e) => e.stage));
  return plan.filter((s) => s.key !== "fit" || seen.has("fit") || type === "full").map((s) => {
    const entries = job.stage_log.filter((e) => e.stage === s.key);
    const done = entries.some((e) => e.status === "completed");
    const failed = entries.some((e) => e.status === "failed");
    const current = job.stage === s.key && job.status === "processing" && !done;
    const last = entries.filter((e) => e.status === "completed").at(-1)?.message;
    return { ...s, done, failed, current, note: last && last !== "completed" ? last : undefined };
  });
}

export function StageList({ job, animated = false }: { job: Job; animated?: boolean }) {
  const stages = jobStages(job, animated);
  return (
    <ol className="space-y-2.5">
      {stages.map((s) => (
        <li key={s.key} className="flex items-start gap-3">
          {s.done ? (
            <CheckCircle2 className="mt-0.5 h-4.5 w-4.5 shrink-0 text-emerald-400" />
          ) : s.failed || (job.status === "failed" && job.stage === s.key) ? (
            <XCircle className="mt-0.5 h-4.5 w-4.5 shrink-0 text-red-400" />
          ) : s.current ? (
            <Loader2 className="mt-0.5 h-4.5 w-4.5 shrink-0 animate-spin text-brand-400" />
          ) : (
            <Circle className="mt-0.5 h-4.5 w-4.5 shrink-0 text-zinc-700" />
          )}
          <div className="min-w-0">
            <div className={clsx("text-sm", s.done || s.current ? "text-zinc-100" : "text-zinc-500")}>{s.label}</div>
            {s.current && <div className="truncate text-xs text-zinc-400">{job.message}</div>}
            {s.note && <div className="truncate text-xs text-zinc-500">{s.note}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}
