"use client";

import clsx from "clsx";
import {
  AlertTriangle, ArrowDown, ArrowUp, Clapperboard, ImageOff, Mic, Palette, Plus, RefreshCw, Save, Search, Sparkles, Trash2, Wand2,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { blankDirection, CharacterOverlay, cleanDirection, DirectionEditor } from "@/components/direction-editor";
import { isActive } from "@/components/project-bits";
import { MediaPreview } from "@/components/scene-media";
import { useProject } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, Checkbox, EmptyState, Field, Input, Modal, Segmented, Select, Textarea } from "@/components/ui";
import { api, assetUrl, formatDuration, wordCount } from "@/lib/api";
import { useAsync, useOptions } from "@/lib/hooks";
import type { Direction, Project, Scene, Timeline } from "@/lib/types";

function sceneSeconds(s: Scene): number {
  return s.clip_duration ?? (s.audio ? s.audio.duration + 0.8 : s.estimated_duration + 0.8);
}

function TimelineBar({ timeline, project, selected, onSelect }: {
  timeline: Timeline | undefined;
  project: Project;
  selected?: string;
  onSelect: (id: string) => void;
}) {
  if (!timeline) return <div className="h-14 animate-pulse rounded-lg bg-zinc-900" />;
  const off = Math.abs(timeline.total - timeline.target) / timeline.target;
  const numbers = Object.fromEntries(project.scenes.map((s) => [s.id, s.number]));
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-xs">
        <span className="text-zinc-400">Timeline</span>
        <span className={clsx(off > 0.1 ? "text-amber-300" : "text-zinc-300")}>
          {formatDuration(timeline.total)} / target {formatDuration(timeline.target)}
          {off > 0.1 && " — duration will be adjusted when rendering"}
        </span>
      </div>
      <div className="flex h-9 gap-0.5 overflow-hidden rounded-lg">
        {timeline.items.map((it) => (
          <button key={`${it.kind}-${it.index}`} title={`${it.kind === "scene" ? `Scene ${numbers[it.scene_id ?? ""]}` : it.kind} · ${it.duration.toFixed(1)}s`}
            onClick={() => it.scene_id && onSelect(it.scene_id)}
            style={{ flexGrow: it.duration, flexBasis: 0 }}
            className={clsx(
              "min-w-1 truncate px-1 text-[11px] transition-colors",
              it.kind !== "scene" ? "cursor-default bg-zinc-800 text-zinc-500" :
                it.scene_id === selected ? "bg-brand-600 text-white" : "bg-zinc-700/70 text-zinc-200 hover:bg-zinc-600",
            )}>
            {it.kind === "scene" ? numbers[it.scene_id ?? ""] : it.kind}
          </button>
        ))}
      </div>
    </div>
  );
}

type Draft = {
  title: string;
  narration: string;
  text_overlay: string;
  keywords: string;
  visual_description: string;
  media_type: "image" | "video";
  motion: string;
  transition: string;
  transition_duration: number;
  duration_override: string;
  animation: Direction | null;
};

function toDraft(s: Scene): Draft {
  return {
    title: s.title,
    narration: s.narration,
    text_overlay: s.text_overlay,
    keywords: s.keywords.join(", "),
    visual_description: s.visual_description,
    media_type: s.media_type,
    motion: s.motion,
    transition: s.transition,
    transition_duration: s.transition_duration,
    duration_override: s.duration_override ? String(s.duration_override) : "",
    animation: cleanDirection(s.animation),
  };
}

function changes(s: Scene, d: Draft): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const base = toDraft(s);
  if (d.title !== base.title) out.title = d.title;
  if (d.narration.trim() !== s.narration) out.narration = d.narration;
  if (d.text_overlay !== base.text_overlay) out.text_overlay = d.text_overlay;
  if (d.keywords !== base.keywords) out.keywords = d.keywords.split(",").map((k) => k.trim()).filter(Boolean);
  if (d.visual_description !== base.visual_description) out.visual_description = d.visual_description;
  if (d.media_type !== base.media_type) out.media_type = d.media_type;
  if (d.motion !== base.motion) out.motion = d.motion;
  if (d.transition !== base.transition) out.transition = d.transition;
  if (d.transition_duration !== base.transition_duration) out.transition_duration = d.transition_duration;
  if (d.duration_override !== base.duration_override) out.duration_override = d.duration_override ? Number(d.duration_override) : 0;
  if (d.animation && JSON.stringify(d.animation) !== JSON.stringify(base.animation)) out.animation = d.animation;
  return out;
}

function SceneEditor({ scene, project, onSelect }: { scene: Scene; project: Project; onSelect: (id: string) => void }) {
  const { refresh, setProject, trackJob, liveJob } = useProject();
  const options = useOptions();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(() => toDraft(scene));
  const [busy, setBusy] = useState<string | null>(null);
  const [regenOpen, setRegenOpen] = useState(false);
  const [regen, setRegen] = useState({ rewrite_narration: false, new_media: true, rerender: false });
  const [addOpen, setAddOpen] = useState(false);
  const [newNarration, setNewNarration] = useState("");
  const locked = isActive(liveJob);
  const diff = changes(scene, draft);
  const dirty = Object.keys(diff).length > 0;
  const position = project.scenes.findIndex((s) => s.id === scene.id);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));
  const animated = project.video_mode === "animated";
  const drawn = scene.media?.provider === "ai_art";
  const place = project.art.find((a) => a.kind === "place" && a.key === draft.animation?.place);

  async function run<T>(name: string, fn: () => Promise<T>, ok?: string): Promise<T | undefined> {
    setBusy(name);
    try {
      const r = await fn();
      if (ok) toast(ok);
      return r;
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
      return undefined;
    } finally {
      setBusy(null);
    }
  }

  const save = () => run("save", async () => {
    if (!draft.narration.trim()) throw new Error("Narration cannot be empty");
    await api.updateScene(scene.id, diff);
    await refresh();
  }, "Scene saved");

  const voice = () => run("voice", async () => {
    if (dirty) await api.updateScene(scene.id, diff);
    await api.sceneVoice(scene.id);
    await refresh();
  }, "Voice-over generated");

  const move = (delta: number) => run("move", async () => {
    const ids = project.scenes.map((s) => s.id);
    const j = position + delta;
    [ids[position], ids[j]] = [ids[j], ids[position]];
    setProject(await api.reorderScenes(project.id, ids));
  });

  const remove = () => {
    if (!window.confirm(`Delete scene ${scene.number}? This cannot be undone.`)) return;
    run("delete", async () => {
      const p = await api.deleteScene(scene.id);
      setProject(p);
      onSelect(p.scenes[Math.max(0, position - 1)]?.id);
    }, "Scene deleted");
  };

  const add = () => run("add", async () => {
    const before = new Set(project.scenes.map((s) => s.id));
    const p = await api.addScene(project.id, { narration: newNarration, after_scene_id: scene.id });
    setProject(p);
    setAddOpen(false);
    setNewNarration("");
    const added = p.scenes.find((s) => !before.has(s.id));
    if (added) onSelect(added.id);
  }, animated ? "Scene added. It is directed and drawn on the next render." : "Scene added — pick media for it");

  const regenerate = () => run("regen", async () => {
    const { job } = await api.regenerateScene(scene.id, regen);
    trackJob(job);
    setRegenOpen(false);
  }, "Regenerating the scene…");

  const autoMedia = () => run("auto", async () => {
    const { job } = await api.autoMedia(scene.id);
    trackJob(job);
  }, "Searching for new media…");

  const usePlace = () => run("place", async () => {
    await api.usePlace(scene.id);
    await refresh();
  }, "Back to the drawn place");

  return (
    <div className="space-y-5">
      <Card
        title={<span>Scene {scene.number} <span className="font-normal text-zinc-400">of {project.scenes.length}</span></span>}
        subtitle={`${scene.role} · ≈ ${sceneSeconds(scene).toFixed(1)}s · planned by ${scene.planner}`}
        actions={
          <>
            <Button size="sm" variant="ghost" title="Move up" disabled={locked || position === 0 || !!busy} onClick={() => move(-1)}><ArrowUp className="h-4 w-4" /></Button>
            <Button size="sm" variant="ghost" title="Move down" disabled={locked || position === project.scenes.length - 1 || !!busy} onClick={() => move(1)}><ArrowDown className="h-4 w-4" /></Button>
            <Button size="sm" variant="ghost" title="Delete scene" disabled={locked || project.scenes.length <= 1 || !!busy} onClick={remove}><Trash2 className="h-4 w-4" /></Button>
          </>
        }>
        <div className="grid gap-5 md:grid-cols-[minmax(0,260px)_minmax(0,1fr)]">
          <div className="space-y-2">
            <MediaPreview scene={{ ...scene, text_overlay: draft.text_overlay }} aspect={project.aspect_ratio} className={project.aspect_ratio === "9:16" ? "mx-auto max-w-[200px]" : ""}>
              {animated && drawn && <CharacterOverlay direction={draft.animation} art={project.art} />}
            </MediaPreview>
            {scene.media && (
              <p className="text-[11px] leading-snug text-zinc-500">
                {scene.media.attribution || `${scene.media.author} · ${scene.media.license}`}
                {scene.media.relevance > 0 && ` · relevance ${Math.round(scene.media.relevance * 100)}%`}
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              <Link href={`/projects/${project.id}/scenes/${scene.id}/media`}
                className={clsx("inline-flex h-8 items-center gap-1.5 rounded-lg bg-brand-600 px-3 text-xs font-medium text-white hover:bg-brand-500", locked && "pointer-events-none opacity-50")}>
                <Search className="h-3.5 w-3.5" /> {animated ? "Use other media" : "Choose media"}
              </Link>
              {!animated && (
                <Button size="sm" variant="secondary" disabled={locked} loading={busy === "auto"} onClick={autoMedia} icon={<RefreshCw className="h-3.5 w-3.5" />}>Find another</Button>
              )}
              {animated && !drawn && place?.status === "ready" && (
                <Button size="sm" variant="secondary" disabled={locked || dirty} title={dirty ? "Save first" : undefined} loading={busy === "place"} onClick={usePlace}
                  icon={<Palette className="h-3.5 w-3.5" />}>Use drawn place</Button>
              )}
            </div>
          </div>
          <div className="space-y-4">
            {scene.media_needs_review && (
              <Alert tone="warning" title="Media needs review">{scene.media_note || "No relevant stock media was found automatically."}</Alert>
            )}
            {scene.error && <Alert tone="danger">{scene.error}</Alert>}
            <Field label="Narration" hint={`${wordCount(draft.narration)} words`}>
              <Textarea rows={5} value={draft.narration} disabled={locked} onChange={(e) => set("narration", e.target.value)} />
            </Field>
            <div className="flex flex-wrap items-center gap-3">
              {scene.audio?.url ? (
                <audio key={scene.audio.id} src={assetUrl(scene.audio.url)} controls className="h-9 max-w-full flex-1" />
              ) : (
                <span className="text-xs text-zinc-500">No voice-over yet — it is generated when rendering.</span>
              )}
              <Button size="sm" variant="secondary" disabled={locked} loading={busy === "voice"} onClick={voice} icon={<Mic className="h-3.5 w-3.5" />}>
                {scene.audio ? "Regenerate voice" : "Generate voice"}
              </Button>
            </div>
          </div>
        </div>
      </Card>

      {animated && (
        <Card title="Animation"
          subtitle={draft.animation
            ? `${scene.animation?.source === "manual" ? "Set by you" : "Chosen by the AI director"}. Changes show in the next render.`
            : undefined}>
          {!options ? null : draft.animation ? (
            <DirectionEditor value={draft.animation} onChange={(d) => set("animation", d)} art={project.art} options={options.animation} disabled={locked} />
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-zinc-400">Not directed yet. The AI picks characters, place, camera and effects on the next render.</p>
              <Button size="sm" variant="secondary" disabled={locked || !project.art.length} onClick={() => set("animation", blankDirection(project.art))}>Direct it myself</Button>
            </div>
          )}
        </Card>
      )}

      <Card title="Visuals & timing">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Scene title"><Input value={draft.title} disabled={locked} onChange={(e) => set("title", e.target.value)} /></Field>
          <Field label="On-screen text" hint="Short headline shown over the footage. Leave empty for none.">
            <Input value={draft.text_overlay} maxLength={120} disabled={locked} onChange={(e) => set("text_overlay", e.target.value)} />
          </Field>
          {!(animated && drawn) && (
            <>
              <Field label="Search keywords" hint="Comma separated; used to find stock media.">
                <Input value={draft.keywords} disabled={locked} onChange={(e) => set("keywords", e.target.value)} />
              </Field>
              <Field label="Preferred media">
                <Segmented value={draft.media_type} onChange={(v) => set("media_type", v)}
                  options={[{ value: "video", label: "Video clip" }, { value: "image", label: "Image" }]} />
              </Field>
            </>
          )}
          <Field label="Visual description" className="md:col-span-2">
            <Textarea rows={2} value={draft.visual_description} disabled={locked} onChange={(e) => set("visual_description", e.target.value)} />
          </Field>
          {!(animated && drawn) && (
            <Field label="Camera motion" hint={animated ? "Used while this scene shows stock media instead of a drawn place." : "Applied to images (Ken Burns effect)."}>
              <Select value={draft.motion} disabled={locked} onChange={(e) => set("motion", e.target.value)}>
                {options?.motions.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              </Select>
            </Field>
          )}
          <Field label="Transition into this scene">
            <div className="flex gap-2">
              <Select aria-label="Transition" value={draft.transition} disabled={locked} onChange={(e) => set("transition", e.target.value)} className="flex-1">
                {options?.transitions.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
              </Select>
              <Select aria-label="Transition length" value={String(draft.transition_duration)} disabled={locked || draft.transition === "cut"} className="w-24"
                onChange={(e) => set("transition_duration", Number(e.target.value))}>
                {[0.3, 0.5, 0.7, 1, 1.5].map((d) => <option key={d} value={d}>{d}s</option>)}
              </Select>
            </div>
          </Field>
          <Field label="Minimum duration (seconds)" hint="Leave empty to follow the narration.">
            <Input type="number" min={0} max={60} step={0.5} value={draft.duration_override} disabled={locked}
              onChange={(e) => set("duration_override", e.target.value)} />
          </Field>
        </div>
      </Card>

      <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-950/90 p-3 backdrop-blur">
        <Button onClick={save} disabled={!dirty || locked} loading={busy === "save"} icon={<Save className="h-4 w-4" />}>Save scene</Button>
        {dirty && <Button variant="ghost" onClick={() => setDraft(toDraft(scene))}>Discard</Button>}
        <div className="flex-1" />
        <Button variant="secondary" disabled={locked} onClick={() => setAddOpen(true)} icon={<Plus className="h-4 w-4" />}>Add scene after</Button>
        <Button variant="secondary" disabled={locked || dirty} title={dirty ? "Save first" : undefined} onClick={() => setRegenOpen(true)} icon={<Wand2 className="h-4 w-4" />}>Regenerate scene</Button>
      </div>

      <Modal open={regenOpen} onClose={() => setRegenOpen(false)} title={`Regenerate scene ${scene.number}`}
        footer={<><Button variant="ghost" onClick={() => setRegenOpen(false)}>Cancel</Button>
          <Button onClick={regenerate} loading={busy === "regen"} disabled={!regen.rewrite_narration && !regen.new_media && !regen.rerender}>Regenerate</Button></>}>
        <div className="space-y-3">
          <Checkbox checked={regen.rewrite_narration} onChange={(v) => setRegen({ ...regen, rewrite_narration: v })}
            label="Rewrite the narration" description="The AI writes a new version of this scene's text, keeping the same length." />
          <Checkbox checked={regen.new_media} onChange={(v) => setRegen({ ...regen, new_media: v })}
            label={animated ? "Re-direct the animation" : "Find new media"}
            description={animated ? "The AI picks characters, place, camera and effects for this scene again." : "Searches again, excluding media already used."} />
          <Checkbox checked={regen.rerender} onChange={(v) => setRegen({ ...regen, rerender: v })}
            label="Re-render the video afterwards" description="Only this scene's clip is rebuilt; the rest is reused." />
        </div>
      </Modal>

      <Modal open={addOpen} onClose={() => setAddOpen(false)} title={`New scene after scene ${scene.number}`}
        footer={<><Button variant="ghost" onClick={() => setAddOpen(false)}>Cancel</Button>
          <Button onClick={add} loading={busy === "add"} disabled={wordCount(newNarration) < 3}>Add scene</Button></>}>
        <Field label="Narration" hint="Keywords are extracted automatically; choose media after adding.">
          <Textarea rows={4} autoFocus value={newNarration} onChange={(e) => setNewNarration(e.target.value)} />
        </Field>
      </Modal>
    </div>
  );
}

export default function ScenesPage() {
  const { project, liveJob, trackJob } = useProject();
  const router = useRouter();
  const toast = useToast();
  const params = useSearchParams();
  const [rendering, setRendering] = useState(false);
  const sceneKey = project.scenes.map((s) => `${s.id}:${s.updated_at}:${s.audio?.id ?? ""}`).join("|");
  const { data: timeline } = useAsync(() => api.timeline(project.id), [project.id, sceneKey, project.updated_at]);
  const selectedId = params.get("scene") && project.scenes.some((s) => s.id === params.get("scene")) ? params.get("scene")! : project.scenes[0]?.id;
  const selected = project.scenes.find((s) => s.id === selectedId);
  const animated = project.video_mode === "animated";
  const reviewCount = useMemo(() => project.scenes.filter((s) => s.media_needs_review || (!animated && !s.media)).length, [project.scenes, animated]);
  const locked = isActive(liveJob);

  const select = (id: string | undefined) => id && router.replace(`/projects/${project.id}/scenes?scene=${id}`, { scroll: false });

  async function render() {
    setRendering(true);
    try {
      const { job } = await api.render(project.id);
      trackJob(job);
      router.push(`/projects/${project.id}/progress`);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
      setRendering(false);
    }
  }

  if (!project.scenes.length) {
    return (
      <EmptyState icon={<Clapperboard className="h-10 w-10" />} title={locked ? "Scenes are being planned…" : "No scenes yet"}>
        {locked ? "They appear here as soon as the script is written." : "Generate the script from the Progress tab."}
      </EmptyState>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-4">
        <div className="min-w-[280px] flex-1">
          <TimelineBar timeline={timeline} project={project} selected={selectedId} onSelect={select} />
        </div>
        <Button size="lg" onClick={render} loading={rendering} disabled={locked} icon={<Sparkles className="h-4 w-4" />}>
          {project.latest_render ? "Re-render video" : "Render video"}
        </Button>
      </div>
      {reviewCount > 0 && (
        <Alert tone="warning">
          {animated
            ? `${reviewCount} scene${reviewCount > 1 ? "s show" : " shows"} stock media or a text card because its place could not be drawn. Redraw the place on the Characters & Places page, or choose media yourself.`
            : `${reviewCount} scene${reviewCount > 1 ? "s use" : " uses"} a text card because no relevant media was found. You can still render, or choose media for ${reviewCount > 1 ? "them" : "it"}.`}
        </Alert>
      )}
      <div className="grid gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
        <ol className="space-y-2 lg:max-h-[calc(100vh-220px)] lg:overflow-y-auto lg:pr-1">
          {project.scenes.map((s) => (
            <li key={s.id}>
              <button onClick={() => select(s.id)}
                className={clsx("flex w-full gap-3 rounded-lg border p-2 text-left transition-colors",
                  s.id === selectedId ? "border-brand-500 bg-brand-500/10" : "border-zinc-800 bg-zinc-900/60 hover:border-zinc-600")}>
                <div className="relative h-14 w-20 shrink-0 overflow-hidden rounded bg-zinc-950">
                  {s.media?.thumbnail_url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={assetUrl(s.media.thumbnail_url)} alt="" className="h-full w-full object-cover" />
                  ) : (
                    <div className="flex h-full items-center justify-center text-zinc-700"><ImageOff className="h-5 w-5" /></div>
                  )}
                  <span className="absolute left-1 top-1 rounded bg-black/70 px-1 text-[10px] text-white">{s.number}</span>
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate text-sm font-medium text-zinc-100">{s.title}</span>
                    {(s.media_needs_review || s.error) && <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-400" />}
                  </div>
                  <p className="line-clamp-2 text-xs text-zinc-400">{s.narration}</p>
                  <div className="mt-0.5 flex gap-1.5 text-[10px] text-zinc-500">
                    <span>{sceneSeconds(s).toFixed(1)}s</span>
                    {s.audio && <Badge className="px-1 py-0 text-[10px]">voice</Badge>}
                  </div>
                </div>
              </button>
            </li>
          ))}
        </ol>
        {selected && <SceneEditor key={`${selected.id}:${selected.updated_at}:${selected.audio?.id ?? ""}:${selected.media?.id ?? ""}`} scene={selected} project={project} onSelect={select} />}
      </div>
    </div>
  );
}
