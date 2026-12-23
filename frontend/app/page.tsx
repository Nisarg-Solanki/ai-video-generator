"use client";

import clsx from "clsx";
import { ArrowRight, Bot, CheckCircle2, Cpu, Film, HardDrive, Image as ImageIcon, Mic, Palette, PlusCircle, Sparkles, Workflow, XCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { isActive, ProjectCard } from "@/components/project-bits";
import { Alert, Button, Card, EmptyState, Input, LinkButton, PageHeader, PageLoader } from "@/components/ui";
import { api } from "@/lib/api";
import { useAsync, useHealth } from "@/lib/hooks";

function StatusTile({ icon, label, ok, message, warn }: { icon: ReactNode; label: string; ok: boolean; message: string; warn?: boolean }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-zinc-800 bg-zinc-950/50 p-3">
      <div className="mt-0.5 text-zinc-400">{icon}</div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 text-sm font-medium text-zinc-100">
          {label}
          {ok ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> : <XCircle className={clsx("h-3.5 w-3.5", warn ? "text-amber-400" : "text-red-400")} />}
        </div>
        <p className="mt-0.5 line-clamp-2 text-xs text-zinc-400">{message}</p>
      </div>
    </div>
  );
}

export default function Dashboard() {
  const router = useRouter();
  const [topic, setTopic] = useState("");
  const { health, error: healthError } = useHealth(10000);
  const { data: projects, loading } = useAsync(() => api.listProjects());

  const total = projects?.length ?? 0;
  const done = projects?.filter((p) => p.status === "completed").length ?? 0;
  const running = projects?.filter((p) => isActive(p.job)).length ?? 0;
  const media = health?.media ?? {};
  const mediaMsg = Object.entries(media)
    .filter(([, m]) => m.ok)
    .map(([n]) => n)
    .join(", ");

  return (
    <div>
      <PageHeader
        title="Studio"
        subtitle="Turn a topic into a narrated, captioned video — everything runs on this computer."
        actions={<LinkButton href="/create" variant="primary" icon={<PlusCircle className="h-4 w-4" />}>New video</LinkButton>}
      />

      <div className="mb-6 overflow-hidden rounded-2xl border border-zinc-800 bg-gradient-to-br from-brand-700/30 via-zinc-900 to-fuchsia-800/20 p-6">
        <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-brand-300">
          <Sparkles className="h-3.5 w-3.5" /> Quick start
        </div>
        <h2 className="mt-2 text-lg font-semibold text-white">What should your next video be about?</h2>
        <form
          className="mt-4 flex flex-col gap-2 sm:flex-row"
          onSubmit={(e) => {
            e.preventDefault();
            router.push(`/create${topic.trim() ? `?topic=${encodeURIComponent(topic.trim())}` : ""}`);
          }}
        >
          <Input
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="e.g. How octopuses change colour"
            className="h-11 flex-1 text-base"
          />
          <Button type="submit" size="lg" icon={<ArrowRight className="h-4 w-4" />}>Continue</Button>
        </form>
        <p className="mt-3 text-xs text-zinc-400">Topic → script → scenes → review → render → download</p>
      </div>

      {healthError && (
        <div className="mb-6">
          <Alert tone="danger" title="Backend not reachable">{healthError}</Alert>
        </div>
      )}
      {health && !health.media.pixabay?.configured && (
        <div className="mb-6">
          <Alert
            tone="info"
            title="Add a free Pixabay API key for stock video footage"
            action={<LinkButton href="/settings" size="sm">Open settings</LinkButton>}
          >
            Without it, videos use openly licensed images from Openverse only (no video clips).
          </Alert>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="System status" className="lg:col-span-2">
          {!health ? (
            <PageLoader label="Checking local services…" />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <StatusTile icon={<Bot className="h-4 w-4" />} label="Script AI" ok={health.llm.ok} message={health.llm.message} />
              <StatusTile icon={<Mic className="h-4 w-4" />} label="Voice" ok={health.tts.ok} message={health.tts.message} />
              <StatusTile
                icon={<ImageIcon className="h-4 w-4" />}
                label="Stock media"
                ok={health.media_ready && !!media.pixabay?.ok}
                warn={health.media_ready}
                message={health.media_ready ? `Using: ${mediaMsg}` :
                  Object.values(media).find((m) => m.enabled && m.configured && !m.ok)?.message ?? "No media provider available"}
              />
              <StatusTile icon={<Film className="h-4 w-4" />} label="Renderer" ok={health.renderer.ok} message={health.renderer.message} />
              <StatusTile icon={<Workflow className="h-4 w-4" />} label="Job worker" ok={health.worker.ok} message={health.worker.message} />
              <StatusTile icon={<HardDrive className="h-4 w-4" />} label="Disk" ok={health.disk.ok} message={`${health.disk.free_gb} GB free`} />
              <StatusTile icon={<Palette className="h-4 w-4" />} label="Animated mode" ok={health.animation.ok} warn
                message={health.animation.ok ? health.animation.image.message : health.animation.message} />
            </div>
          )}
        </Card>
        <Card title="Overview">
          <dl className="grid grid-cols-3 gap-3 text-center">
            {[
              ["Videos", total],
              ["Completed", done],
              ["Running", running],
            ].map(([k, v]) => (
              <div key={k} className="rounded-lg bg-zinc-950/60 py-4">
                <dd className="text-2xl font-semibold text-white">{v}</dd>
                <dt className="mt-1 text-xs text-zinc-400">{k}</dt>
              </div>
            ))}
          </dl>
          <div className="mt-4 flex items-center gap-2 rounded-lg bg-zinc-950/60 p-3 text-xs text-zinc-400">
            <Cpu className="h-4 w-4 shrink-0" />
            Runs on CPU: Ollama ({health?.llm.model ?? "LLM"}), Piper voices and FFmpeg. No paid APIs.
          </div>
        </Card>
      </div>

      <div className="mt-8 mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-zinc-200">Recent videos</h2>
        {total > 0 && <LinkButton href="/projects" variant="ghost" size="sm">View all</LinkButton>}
      </div>
      {loading ? (
        <PageLoader />
      ) : !projects?.length ? (
        <EmptyState icon={<Film className="h-8 w-8" />} title="No videos yet" action={<LinkButton href="/create" variant="primary">Create your first video</LinkButton>}>
          Enter a topic and the studio writes the script, finds footage, records narration and renders the video.
        </EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {projects.slice(0, 8).map((p) => (
            <ProjectCard key={p.id} project={p} />
          ))}
        </div>
      )}
    </div>
  );
}
