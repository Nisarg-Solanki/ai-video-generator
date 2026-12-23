"use client";

import clsx from "clsx";
import { ArrowLeft, Clapperboard, FileText, Film, Gauge, Mic2, Palette } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { isActive, StatusBadge } from "@/components/project-bits";
import { ProjectContext } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { EmptyState, LinkButton, PageLoader, ProgressBar } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useProjectStream } from "@/lib/hooks";
import type { Job, Project } from "@/lib/types";

/** Pick the freshest information about the newest job from several sources. */
function newestJob(...jobs: (Job | null | undefined)[]): Job | null {
  const list = jobs.filter((j): j is Job => !!j);
  list.sort((a, b) => b.created_at.localeCompare(a.created_at) || b.updated_at.localeCompare(a.updated_at));
  return list[0] ?? null;
}

const TABS = [
  { href: "script", label: "Script", icon: FileText },
  { href: "art", label: "Characters & Places", icon: Palette, animatedOnly: true },
  { href: "scenes", label: "Scenes", icon: Clapperboard },
  { href: "voice", label: "Voice & Audio", icon: Mic2 },
  { href: "progress", label: "Progress", icon: Gauge },
  { href: "preview", label: "Preview", icon: Film },
];

export default function ProjectLayout({ children }: { children: ReactNode }) {
  const { id } = useParams<{ id: string }>();
  const pathname = usePathname();
  const toast = useToast();
  const [project, setProject] = useState<Project | undefined>();
  const [error, setError] = useState<{ message: string; status: number } | null>(null);
  const [tracked, setTracked] = useState<Job | null>(null);

  const refresh = useCallback(async () => {
    try {
      const p = await api.getProject(id);
      setProject(p);
      setError(null);
      return p;
    } catch (e) {
      setError({ message: e instanceof Error ? e.message : String(e), status: e instanceof ApiError ? e.status : 0 });
      return undefined;
    }
  }, [id]);

  useEffect(() => {
    let alive = true;
    api.getProject(id).then(
      (p) => alive && (setProject(p), setError(null)),
      (e) => alive && setError({ message: e instanceof Error ? e.message : String(e), status: e instanceof ApiError ? e.status : 0 }),
    );
    return () => {
      alive = false;
    };
  }, [id]);

  const onFinished = useCallback(
    (job: Job) => {
      refresh();
      if (job.status === "completed") toast(`${job.label} finished`);
      else if (job.status === "failed") toast(`${job.label} failed: ${job.error ?? "see the Progress tab"}`, "error");
      else if (job.status === "cancelled") toast(`${job.label} cancelled`, "info");
    },
    [refresh, toast],
  );

  // the active state is derived from the freshest job snapshot we have
  const preJob = newestJob(tracked, project?.job);
  const stream = useProjectStream(id, isActive(preJob), onFinished);
  const job = newestJob(stream?.job, tracked, project?.job);

  // reload the project when a running job moves to a new stage so pages show partial results
  const stageKey = isActive(stream?.job) ? `${stream?.job?.id}:${stream?.job?.stage}` : "";
  const lastStage = useRef("");
  useEffect(() => {
    if (stageKey && stageKey !== lastStage.current) {
      lastStage.current = stageKey;
      refresh();
    }
  }, [stageKey, refresh]);

  const value = useMemo(
    () =>
      project
        ? {
            project,
            refresh,
            setProject,
            liveJob: job,
            workers: stream?.workers ?? null,
            trackJob: (j: Job) => setTracked(j),
          }
        : null,
    [project, refresh, job, stream?.workers],
  );

  if (error && !project) {
    return (
      <EmptyState icon={<Film className="h-10 w-10" />} title={error.status === 404 ? "Project not found" : "Could not load the project"}
        action={<LinkButton href="/projects">Back to My Videos</LinkButton>}>
        {error.message}
      </EmptyState>
    );
  }
  if (!value || !project) return <PageLoader label="Loading project…" />;

  const running = isActive(job);
  const current = pathname.split("/")[3] ?? "";

  return (
    <ProjectContext.Provider value={value}>
      <div className="mb-6">
        <Link href="/projects" className="mb-3 inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-200">
          <ArrowLeft className="h-3.5 w-3.5" /> My Videos
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h1 className="truncate text-xl font-semibold tracking-tight text-white">{project.title}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-zinc-400">
              <StatusBadge status={project.status} />
              <span>{project.aspect_ratio}</span>·<span>{project.duration_target === 120 ? "2 min" : "1 min"}</span>·
              <span className="capitalize">{project.style}</span>·<span>{project.scenes.length} scenes</span>
              {project.video_mode === "animated" && <>·<span className="text-brand-300">Animated</span></>}
            </div>
          </div>
          {running && job && current !== "progress" && (
            <Link href={`/projects/${id}/progress`} className="w-64 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 hover:border-zinc-600">
              <div className="flex justify-between text-xs">
                <span className="text-zinc-200">{job.label}</span>
                <span className="text-zinc-400">{Math.round(job.progress)}%</span>
              </div>
              <ProgressBar value={job.progress} className="mt-1.5 h-1.5" />
              <div className="mt-1 truncate text-[11px] text-zinc-500">{job.message}</div>
            </Link>
          )}
        </div>
        <nav className="mt-5 flex gap-1 overflow-x-auto border-b border-zinc-800">
          {TABS.filter((t) => !t.animatedOnly || project.video_mode === "animated").map((t) => {
            const active = current === t.href;
            return (
              <Link key={t.href} href={`/projects/${id}/${t.href}`}
                className={clsx(
                  "-mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm transition-colors",
                  active ? "border-brand-500 text-white" : "border-transparent text-zinc-400 hover:text-zinc-200",
                )}>
                <t.icon className="h-4 w-4" />
                {t.label}
                {t.href === "progress" && running && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-400" />}
              </Link>
            );
          })}
        </nav>
      </div>
      {children}
    </ProjectContext.Provider>
  );
}
