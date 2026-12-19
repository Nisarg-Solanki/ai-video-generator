"use client";

import clsx from "clsx";
import { Captions, Download, FileText, Film, Pencil, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";
import { isActive } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, EmptyState, LinkButton } from "@/components/ui";
import { api, assetUrl, formatBytes, formatDuration, timeAgo } from "@/lib/api";
import type { Render } from "@/lib/types";

function DownloadLink({ href, icon, children, primary }: { href: string | null | undefined; icon: ReactNode; children: ReactNode; primary?: boolean }) {
  if (!href) return null;
  return (
    <a href={assetUrl(href)} download
      className={clsx("inline-flex h-9 items-center gap-2 rounded-lg px-4 text-sm font-medium transition-colors",
        primary ? "bg-brand-600 text-white hover:bg-brand-500" : "border border-zinc-700 bg-zinc-800 text-zinc-100 hover:bg-zinc-700")}>
      {icon}
      {children}
    </a>
  );
}

export default function PreviewPage() {
  const { project, liveJob, trackJob } = useProject();
  const router = useRouter();
  const toast = useToast();
  const video = useRef<HTMLVideoElement>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [time, setTime] = useState(0);
  const [busy, setBusy] = useState(false);
  const renders = project.renders.filter((r) => r.exists);
  const render: Render | undefined = renders.find((r) => r.id === selectedId) ?? renders[0];
  const running = isActive(liveJob);

  async function rerender() {
    setBusy(true);
    try {
      const { job } = await api.render(project.id);
      trackJob(job);
      router.push(`/projects/${project.id}/progress`);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
      setBusy(false);
    }
  }

  if (!render) {
    return (
      <EmptyState icon={<Film className="h-10 w-10" />} title={running ? "The video is not ready yet" : "No video rendered yet"}
        action={running ? <LinkButton href={`/projects/${project.id}/progress`}>Show progress</LinkButton> :
          <Button onClick={rerender} loading={busy} disabled={!project.scenes.length} icon={<Sparkles className="h-4 w-4" />}>Render video</Button>}>
        {project.scenes.length ? "Review the scenes, then render the final MP4." : "Generate the script and scenes first."}
      </EmptyState>
    );
  }

  const edited = project.render_stale;
  const sceneById = Object.fromEntries(project.scenes.map((s) => [s.id, s]));
  const vertical = render.height > render.width;
  // items overlap during transitions: the active one is the last that has started
  const activeIndex = render.timeline.reduce((acc, it, i) => (time >= it.start ? i : acc), 0);
  const credits = project.scenes.filter((s) => s.media && s.media.provider !== "upload" && s.media.provider !== "generated");

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-4">
        <div className={clsx("overflow-hidden rounded-xl border border-zinc-800 bg-black", vertical && "mx-auto max-w-sm")}>
          <video ref={video} key={render.id} src={assetUrl(render.url)} poster={assetUrl(render.thumbnail_url)} controls playsInline
            className="block h-auto max-h-[75vh] w-full" onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)} />
        </div>
        <div className="flex gap-1 overflow-x-auto pb-1">
          {render.timeline.map((it, i) => {
            const scene = it.scene_id ? sceneById[it.scene_id] : undefined;
            const active = i === activeIndex;
            return (
              <button key={`${it.kind}-${it.index}`} onClick={() => { if (video.current) { video.current.currentTime = it.start + 0.05; video.current.play(); } }}
                style={{ flexGrow: it.duration, flexBasis: 0 }}
                title={scene ? `${scene.title} · ${formatDuration(it.start)}` : it.kind}
                className={clsx("min-w-12 rounded-md border px-2 py-1.5 text-left text-[11px] transition-colors",
                  active ? "border-brand-500 bg-brand-500/15 text-white" : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:border-zinc-600")}>
                <div className="truncate font-medium">{it.kind === "scene" ? `${scene ? scene.number : it.index}. ${scene?.title ?? "Scene"}` : it.kind === "intro" ? "Intro" : "Outro"}</div>
                <div className="text-zinc-500">{formatDuration(it.start)}</div>
              </button>
            );
          })}
        </div>
        {edited && !running && (
          <Alert tone="info" title="You have edits since this render" action={<Button size="sm" onClick={rerender} loading={busy}>Re-render</Button>}>
            Only the scenes you changed are rebuilt; the rest is reused from the cache.
          </Alert>
        )}
        {project.warnings.length > 0 && <Alert tone="warning" title="Notes">{project.warnings.join("\n")}</Alert>}
      </div>

      <div className="space-y-4">
        <Card title="Download">
          <div className="flex flex-col gap-2">
            <DownloadLink href={render.download_url} icon={<Download className="h-4 w-4" />} primary>Download MP4 · {formatBytes(render.file_size)}</DownloadLink>
            <div className="flex flex-wrap gap-2">
              <DownloadLink href={render.srt_url} icon={<Captions className="h-4 w-4" />}>Subtitles (.srt)</DownloadLink>
              <DownloadLink href={render.credits_url} icon={<FileText className="h-4 w-4" />}>Credits</DownloadLink>
            </div>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-y-1.5 text-xs">
            <dt className="text-zinc-500">Duration</dt><dd className="text-right text-zinc-200">{formatDuration(render.duration)} <span className="text-zinc-500">/ {formatDuration(project.duration_target)}</span></dd>
            <dt className="text-zinc-500">Resolution</dt><dd className="text-right text-zinc-200">{render.width}×{render.height} · {render.fps} fps</dd>
            <dt className="text-zinc-500">Audio / subtitles</dt><dd className="text-right text-zinc-200">{render.has_audio ? "AAC" : "none"} / {render.has_subtitles ? "embedded" : "none"}</dd>
            <dt className="text-zinc-500">Rendered</dt><dd className="text-right text-zinc-200">{timeAgo(render.created_at)} in {Math.round(render.render_seconds)}s</dd>
          </dl>
        </Card>

        <Card>
          <div className="flex flex-col gap-2">
            <LinkButton href={`/projects/${project.id}/scenes`} icon={<Pencil className="h-4 w-4" />}>Edit scenes</LinkButton>
            <Button variant="secondary" onClick={rerender} loading={busy} disabled={running} icon={<Sparkles className="h-4 w-4" />}>Re-render</Button>
          </div>
        </Card>

        {renders.length > 1 && (
          <Card title="Versions">
            <ul className="space-y-1.5">
              {renders.map((r, i) => (
                <li key={r.id}>
                  <button onClick={() => setSelectedId(r.id)}
                    className={clsx("flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-xs",
                      r.id === render.id ? "bg-zinc-800 text-white" : "text-zinc-400 hover:bg-zinc-800/60")}>
                    <span>{timeAgo(r.created_at)}{i === 0 && <Badge tone="brand" className="ml-2">latest</Badge>}</span>
                    <span>{formatDuration(r.duration)} · {formatBytes(r.file_size)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {credits.length > 0 && (
          <Card title="Media credits">
            <ul className="space-y-2 text-[11px] leading-snug text-zinc-400">
              {credits.map((s) => (
                <li key={s.id}>
                  <span className="text-zinc-300">#{s.number}</span>{" "}
                  {s.media!.source_page_url ? (
                    <a href={s.media!.source_page_url} target="_blank" rel="noreferrer" className="hover:text-zinc-200">{s.media!.attribution || `${s.media!.author} (${s.media!.provider})`}</a>
                  ) : (s.media!.attribution || `${s.media!.author} (${s.media!.provider})`)}
                  <span className="text-zinc-600"> · {s.media!.license}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </div>
  );
}
