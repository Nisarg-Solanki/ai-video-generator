"use client";

import clsx from "clsx";
import { Clapperboard, Film, Gauge, ImageOff, RotateCcw, Sparkles, XCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { isActive, StageList } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, EmptyState, LinkButton, ProgressBar } from "@/components/ui";
import { api, assetUrl, formatDuration, timeAgo } from "@/lib/api";
import type { Job } from "@/lib/types";

const JOB_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info" | "brand"> = {
  pending: "neutral",
  processing: "info",
  completed: "success",
  failed: "danger",
  cancelled: "warning",
};

function elapsed(job: Job, now: number): string {
  if (!job.started_at) return "";
  const end = job.finished_at ? new Date(job.finished_at).getTime() : now;
  return formatDuration((end - new Date(job.started_at).getTime()) / 1000);
}

function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

function producesVideo(job: Job): boolean {
  return job.job_type === "render" || job.stage_log.some((e) => e.stage === "render");
}

export default function ProgressPage() {
  const { project, liveJob: job, workers, trackJob, refresh } = useProject();
  const router = useRouter();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const running = isActive(job);
  const now = useNow(running);

  async function act(name: string, fn: () => Promise<{ job: Job } | Job>, then?: string) {
    setBusy(name);
    try {
      const res = await fn();
      const j = "job" in res && (res as { job: Job }).job ? (res as { job: Job }).job : (res as Job);
      trackJob(j);
      await refresh();
      if (then) router.push(then);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }

  if (!job) {
    return (
      <EmptyState icon={<Gauge className="h-10 w-10" />} title="Nothing has run yet"
        action={<Button onClick={() => act("gen", () => api.generateScript(project.id, false))} loading={busy === "gen"} icon={<Sparkles className="h-4 w-4" />}>Generate script & scenes</Button>}>
        Start by generating the script and scenes for this project.
      </EmptyState>
    );
  }

  const failed = job.status === "failed";
  const done = job.status === "completed";
  const needsReview = project.scenes.filter((s) => s.media_needs_review);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <div className="space-y-6">
        <Card>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-white">{job.label}</h2>
                <Badge tone={JOB_TONE[job.status]}>{job.status}</Badge>
                {job.attempts > 1 && <Badge tone="warning">attempt {job.attempts}/{job.max_attempts}</Badge>}
              </div>
              <p className="mt-1 text-sm text-zinc-400">
                {running ? job.message || "Waiting for the worker…" : done ? `Finished ${timeAgo(job.finished_at)}` : failed ? "Stopped with an error" : "Cancelled"}
              </p>
            </div>
            <div className="text-right">
              <div className="text-3xl font-semibold tabular-nums text-white">{Math.round(job.progress)}%</div>
              <div className="text-xs text-zinc-500">{elapsed(job, now) && `${running ? "elapsed" : "took"} ${elapsed(job, now)}`}</div>
            </div>
          </div>
          <ProgressBar value={job.progress} className="mt-4 h-2.5" tone={failed ? "danger" : done ? "success" : "brand"} />

          {job.status === "pending" && workers === 0 && (
            <div className="mt-4">
              <Alert tone="warning" title="No worker is running">
                Jobs are processed by the background worker. Start everything with ./start.sh (or run `python -m backend.workers.worker`).
              </Alert>
            </div>
          )}
          {job.cancel_requested && running && (
            <div className="mt-4"><Alert tone="info">Cancelling after the current step…</Alert></div>
          )}
          {failed && job.error && (
            <div className="mt-4"><Alert tone="danger" title="What went wrong">{job.error}</Alert></div>
          )}

          <div className="mt-5 flex flex-wrap gap-2">
            {running && !job.cancel_requested && (
              <Button variant="secondary" icon={<XCircle className="h-4 w-4" />} loading={busy === "cancel"}
                onClick={() => act("cancel", () => api.cancelJob(job.id))}>Cancel</Button>
            )}
            {(failed || job.status === "cancelled") && (
              <Button icon={<RotateCcw className="h-4 w-4" />} loading={busy === "retry"} onClick={() => act("retry", () => api.retryJob(job.id))}>
                Retry from where it stopped
              </Button>
            )}
            {done && producesVideo(job) && project.latest_render && (
              <LinkButton href={`/projects/${project.id}/preview`} variant="primary" icon={<Film className="h-4 w-4" />}>Watch the video</LinkButton>
            )}
            {done && !producesVideo(job) && project.scenes.length > 0 && (
              <>
                <LinkButton href={`/projects/${project.id}/scenes`} variant="secondary" icon={<Clapperboard className="h-4 w-4" />}>Review scenes</LinkButton>
                <Button icon={<Sparkles className="h-4 w-4" />} loading={busy === "render"}
                  onClick={() => act("render", () => api.render(project.id))}>Render video now</Button>
              </>
            )}
          </div>
        </Card>

        {done && needsReview.length > 0 && (
          <Alert tone="warning" title={`${needsReview.length} scene${needsReview.length > 1 ? "s" : ""} need a better picture`}
            action={<LinkButton size="sm" href={`/projects/${project.id}/scenes?scene=${needsReview[0].id}`}>Fix</LinkButton>}>
            No sufficiently relevant stock media was found, so a text card is used instead. Pick or upload media for:{" "}
            {needsReview.map((s) => `#${s.number} ${s.title}`).join(", ")}
          </Alert>
        )}
        {project.warnings.length > 0 && (
          <Alert tone="warning" title="Notes">
            {project.warnings.join("\n")}
          </Alert>
        )}

        {project.scenes.length > 0 && (
          <Card title="Scenes" subtitle={project.script?.title ? `“${project.script.title}”` : undefined}>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
              {project.scenes.map((s) => (
                <button key={s.id} onClick={() => router.push(`/projects/${project.id}/scenes?scene=${s.id}`)}
                  className="group overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950 text-left hover:border-zinc-600">
                  <div className="relative aspect-video bg-zinc-900">
                    {s.media?.thumbnail_url ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={assetUrl(s.media.thumbnail_url)} alt="" className="h-full w-full object-cover" />
                    ) : (
                      <div className="flex h-full items-center justify-center text-zinc-700"><ImageOff className="h-6 w-6" /></div>
                    )}
                    <span className="absolute left-1.5 top-1.5 rounded bg-black/70 px-1.5 text-[11px] text-white">#{s.number}</span>
                    {s.media_needs_review && <span className="absolute right-1.5 top-1.5 rounded bg-amber-500/90 px-1.5 text-[11px] text-black">review</span>}
                  </div>
                  <div className="p-2">
                    <div className="truncate text-xs font-medium text-zinc-200">{s.title}</div>
                    <div className="line-clamp-2 text-[11px] text-zinc-500">{s.narration}</div>
                  </div>
                </button>
              ))}
            </div>
          </Card>
        )}
      </div>

      <div className="space-y-6">
        <Card title="Steps">
          <StageList job={job} animated={project.video_mode === "animated"} />
        </Card>
        {project.jobs.length > 1 && (
          <Card title="History">
            <ul className="space-y-2 text-sm">
              {project.jobs.map((j) => (
                <li key={j.id} className={clsx("flex items-center justify-between gap-2", j.id === job.id && "font-medium")}>
                  <span className="truncate text-zinc-300">{j.label}</span>
                  <span className="flex shrink-0 items-center gap-2 text-xs text-zinc-500">
                    {timeAgo(j.created_at)}
                    <Badge tone={JOB_TONE[j.status]}>{j.status}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </div>
  );
}
