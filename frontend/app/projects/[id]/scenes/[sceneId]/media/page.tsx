"use client";

import clsx from "clsx";
import { ArrowLeft, Check, ExternalLink, History, ImageIcon, Search, Upload, Video } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { aspectClass, isActive } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { MediaPreview } from "@/components/scene-media";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, EmptyState, Input, Segmented, Select, Spinner } from "@/components/ui";
import { api, assetUrl, formatDuration } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import type { MediaAsset, MediaCandidate, Project, Scene } from "@/lib/types";

type SearchResult = Awaited<ReturnType<typeof api.searchMedia>>;

function CandidateCard({ c, aspect, onPick, picking, disabled }: {
  c: MediaCandidate;
  aspect: string;
  onPick: () => void;
  picking: boolean;
  disabled: boolean;
}) {
  const [hover, setHover] = useState(false);
  const videoPreview = c.media_type === "video" ? c.download_url : null;
  return (
    <div className="group overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900/60" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      <div className={clsx("relative overflow-hidden bg-zinc-950", aspectClass(aspect))}>
        {hover && videoPreview ? (
          <video src={videoPreview} poster={c.preview_url} className="h-full w-full object-cover" muted autoPlay loop playsInline />
        ) : (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={c.preview_url} alt={c.title} loading="lazy" className="h-full w-full object-cover" referrerPolicy="no-referrer" />
        )}
        <div className="absolute left-1.5 top-1.5 flex gap-1">
          <Badge className="bg-black/70">{c.media_type === "video" ? <Video className="h-3 w-3" /> : <ImageIcon className="h-3 w-3" />}{c.provider}</Badge>
          {c.duration ? <Badge className="bg-black/70">{formatDuration(c.duration)}</Badge> : null}
        </div>
        <span className={clsx("absolute right-1.5 top-1.5 rounded px-1.5 py-0.5 text-[11px] font-medium",
          c.score >= 0.5 ? "bg-emerald-500/90 text-black" : c.score >= 0.25 ? "bg-amber-400/90 text-black" : "bg-zinc-700/90 text-zinc-200")}>
          {Math.round(c.score * 100)}% match
        </span>
        <div className="absolute inset-x-0 bottom-0 flex justify-end bg-gradient-to-t from-black/80 to-transparent p-2 opacity-0 transition-opacity group-hover:opacity-100">
          <Button size="sm" onClick={onPick} loading={picking} disabled={disabled}>Use this</Button>
        </div>
      </div>
      <div className="space-y-0.5 p-2 text-[11px] leading-snug">
        <div className="truncate text-zinc-300" title={c.title || c.tags.join(", ")}>{c.title || c.tags.slice(0, 5).join(", ")}</div>
        <div className="flex items-center justify-between gap-2 text-zinc-500">
          <span className="truncate">{c.author} · {c.license}</span>
          <span className="shrink-0">{c.width}×{c.height}</span>
        </div>
        {c.page_url && (
          <a href={c.page_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-zinc-500 hover:text-zinc-300">
            source <ExternalLink className="h-3 w-3" />
          </a>
        )}
      </div>
    </div>
  );
}

function MediaPicker({ project, scene }: { project: Project; scene: Scene }) {
  const { refresh, liveJob } = useProject();
  const router = useRouter();
  const toast = useToast();
  // stock APIs match every term, so start broad (≤ 3 words); the keyword chips refine it
  const [query, setQuery] = useState(() => {
    const two = scene.keywords.slice(0, 2).join(" ");
    return (two.split(/\s+/).length <= 3 ? two : scene.keywords[0]) || scene.title;
  });
  const [mediaType, setMediaType] = useState<"video" | "image">(scene.media_type);
  const [provider, setProvider] = useState("");
  const [result, setResult] = useState<SearchResult | null>(null);
  const [searching, setSearching] = useState(false);
  const [picking, setPicking] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const history = useAsync(() => api.mediaHistory(scene.id), [scene.id]);
  const locked = isActive(liveJob);
  const back = `/projects/${project.id}/scenes?scene=${scene.id}`;

  async function search(e?: FormEvent) {
    e?.preventDefault();
    if (!query.trim()) return;
    setSearching(true);
    try {
      setResult(await api.searchMedia({ q: query.trim(), media_type: mediaType, provider, project_id: project.id }));
    } catch (err) {
      toast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setSearching(false);
    }
  }

  async function done(fn: () => Promise<unknown>, key: string, message: string) {
    setPicking(key);
    try {
      await fn();
      await refresh();
      toast(message);
      router.push(back);
    } catch (err) {
      toast(err instanceof Error ? err.message : String(err), "error");
      setPicking(null);
    }
  }

  const pick = (c: MediaCandidate) => done(() => api.selectMedia(scene.id, c), `${c.provider}:${c.provider_id}`, "Media downloaded and applied");
  const use = (m: MediaAsset) => done(() => api.useMedia(scene.id, m.id), m.id, "Media applied");
  const upload = (file: File) => done(() => api.uploadMedia(scene.id, file), "upload", "Upload applied");

  return (
    <div className="space-y-5">
      <Link href={back} className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-200">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to scene {scene.number}
      </Link>
      {locked && <Alert tone="info">A job is running for this project; media can be changed when it finishes.</Alert>}
      <div className="grid gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title={`Scene ${scene.number}: ${scene.title}`}>
            <MediaPreview scene={scene} aspect={project.aspect_ratio} className={project.aspect_ratio === "9:16" ? "mx-auto max-w-[180px]" : ""} />
            <p className="mt-3 text-xs leading-relaxed text-zinc-400">{scene.narration}</p>
            {scene.visual_description && <p className="mt-2 text-xs italic text-zinc-500">Visual idea: {scene.visual_description}</p>}
            <div className="mt-3 flex flex-wrap gap-1">
              {scene.keywords.map((k) => (
                <button key={k} onClick={() => setQuery(k)} className="rounded bg-zinc-800 px-1.5 py-0.5 text-[11px] text-zinc-300 hover:bg-zinc-700">{k}</button>
              ))}
            </div>
          </Card>
          <Card title="Upload your own">
            <p className="mb-3 text-xs text-zinc-400">Images (JPG, PNG, WebP) or videos (MP4, MOV, WebM). Only upload media you have the rights to use.</p>
            <input ref={fileRef} type="file" accept="image/*,video/*" className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }} />
            <Button variant="secondary" className="w-full" disabled={locked} loading={picking === "upload"} onClick={() => fileRef.current?.click()} icon={<Upload className="h-4 w-4" />}>
              Choose file
            </Button>
          </Card>
          {history.data && history.data.length > 0 && (
            <Card title={<span className="flex items-center gap-1.5"><History className="h-4 w-4" />Used before in this scene</span>}>
              <div className="grid grid-cols-2 gap-2">
                {history.data.map((m) => (
                  <button key={m.id} disabled={locked || m.id === scene.media?.id || !!picking} onClick={() => use(m)}
                    className={clsx("relative overflow-hidden rounded border", m.id === scene.media?.id ? "border-brand-500" : "border-zinc-800 hover:border-zinc-500")}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={assetUrl(m.thumbnail_url)} alt="" className="aspect-video w-full object-cover" />
                    {m.id === scene.media?.id && <Check className="absolute right-1 top-1 h-4 w-4 rounded bg-brand-600 p-0.5 text-white" />}
                    {picking === m.id && <div className="absolute inset-0 flex items-center justify-center bg-black/60"><Spinner /></div>}
                  </button>
                ))}
              </div>
            </Card>
          )}
        </div>

        <div className="space-y-4">
          <form onSubmit={search} className="flex flex-wrap gap-2">
            <Input aria-label="Search keywords" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search stock media…" className="min-w-[200px] flex-1" />
            <Segmented value={mediaType} onChange={setMediaType} options={[{ value: "video", label: "Videos" }, { value: "image", label: "Images" }]} />
            <Select aria-label="Source" value={provider} onChange={(e) => setProvider(e.target.value)} className="w-40">
              <option value="">All sources</option>
              {(result?.providers ?? [{ name: "pixabay" }, { name: "pexels" }, { name: "openverse" }]).map((p) => (
                <option key={p.name} value={p.name}>{p.name}</option>
              ))}
            </Select>
            <Button type="submit" loading={searching} icon={<Search className="h-4 w-4" />}>Search</Button>
          </form>
          {result?.errors.map((err) => <Alert key={err} tone="warning">{err}</Alert>)}
          {!result && !searching && (
            <EmptyState icon={<Search className="h-10 w-10" />} title="Search free stock media"
              action={<Button onClick={() => search()} icon={<Search className="h-4 w-4" />}>Search “{query}”</Button>}>
              Results come from the enabled providers (Pixabay, Pexels, Openverse) with their licenses. Higher match = more keywords in common with this scene.
            </EmptyState>
          )}
          {searching && <div className="flex justify-center py-16"><Spinner className="h-6 w-6" /></div>}
          {result && !searching && result.results.length === 0 && (
            <EmptyState title="No results">
              {mediaType === "video" && result.providers.every((p) => !p.videos)
                ? "None of the enabled providers offers videos. Add a free Pixabay or Pexels key in Settings, or search images."
                : "Try different or fewer keywords, or switch between videos and images."}
            </EmptyState>
          )}
          {result && !searching && result.results.length > 0 && (
            <div className={clsx("grid gap-3", project.aspect_ratio === "9:16" ? "grid-cols-2 sm:grid-cols-3 xl:grid-cols-5" : "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3")}>
              {result.results.map((c) => (
                <CandidateCard key={`${c.provider}:${c.provider_id}`} c={c} aspect={project.aspect_ratio} onPick={() => pick(c)}
                  picking={picking === `${c.provider}:${c.provider_id}`} disabled={locked || !!picking} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function MediaPage() {
  const { sceneId } = useParams<{ sceneId: string }>();
  const { project } = useProject();
  const scene = project.scenes.find((s) => s.id === sceneId);
  if (!scene) {
    return <EmptyState title="Scene not found" action={<Link href={`/projects/${project.id}/scenes`} className="text-sm text-brand-300">Back to scenes</Link>} />;
  }
  return <MediaPicker key={scene.id} project={project} scene={scene} />;
}
