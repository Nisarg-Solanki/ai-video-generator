"use client";

import clsx from "clsx";
import { ImagePlus, Palette, Plus, RefreshCw, Save, Sparkles, Trash2, Upload, Users } from "lucide-react";
import { useRef, useState } from "react";
import { isActive } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, EmptyState, Field, Input, Modal, Segmented, Textarea } from "@/components/ui";
import { api, assetUrl } from "@/lib/api";
import { useHealth, useOptions } from "@/lib/hooks";
import type { ArtAsset, Project } from "@/lib/types";

const CHECKER = {
  backgroundImage: "conic-gradient(#27272a 25%, #3f3f46 0 50%, #27272a 0 75%, #3f3f46 0)",
  backgroundSize: "20px 20px",
};

function usedIn(project: Project, a: ArtAsset): number[] {
  return project.scenes
    .filter((s) => (a.kind === "place" ? s.animation?.place === a.key : s.animation?.characters.some((c) => c.id === a.key)))
    .map((s) => s.number);
}

function ArtCard({ asset, project, locked }: { asset: ArtAsset; project: Project; locked: boolean }) {
  const { refresh, setProject, trackJob } = useProject();
  const toast = useToast();
  const [name, setName] = useState(asset.name);
  const [look, setLook] = useState(asset.look);
  const [busy, setBusy] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const dirty = name.trim() !== asset.name || look.trim() !== asset.look;
  const scenes = usedIn(project, asset);
  const img = asset.kind === "character" ? asset.cutout_url ?? asset.image_url : asset.image_url;
  const ratio = asset.kind === "character" ? "aspect-[3/4]" : project.aspect_ratio === "9:16" ? "aspect-[9/16]" : project.aspect_ratio === "1:1" ? "aspect-square" : "aspect-video";

  async function run(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key);
    try {
      await fn();
      if (ok) toast(ok);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/60">
      <div className={clsx("relative flex items-center justify-center", ratio)} style={asset.kind === "character" ? CHECKER : undefined}>
        {img ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={assetUrl(img)} alt={asset.name} className={clsx("h-full w-full", asset.kind === "character" ? "object-contain" : "object-cover")} />
        ) : (
          <div className="px-4 text-center text-xs text-zinc-400">
            {asset.status === "failed" ? "Could not be drawn" : "Not drawn yet"}
          </div>
        )}
        <div className="absolute left-2 top-2 flex gap-1">
          {asset.status === "pending" && <Badge tone="warning">To draw</Badge>}
          {asset.status === "failed" && <Badge tone="danger">Failed</Badge>}
          {asset.source === "upload" && <Badge>Your picture</Badge>}
        </div>
      </div>
      <div className="space-y-3 p-3">
        {asset.error && <Alert tone={asset.status === "failed" ? "danger" : "warning"}>{asset.error}</Alert>}
        <Field label="Name"><Input value={name} disabled={locked} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Look" hint="What the picture shows. Changing it redraws this art with the next job.">
          <Textarea rows={3} value={look} disabled={locked} onChange={(e) => setLook(e.target.value)} />
        </Field>
        <p className="text-[11px] text-zinc-500">
          {scenes.length ? `In scene${scenes.length > 1 ? "s" : ""} ${scenes.join(", ")}` : "Not used in any scene yet"}
          {asset.seconds ? ` · drawn in ${Math.round(asset.seconds)}s` : ""}
          {asset.cutout_method ? ` · cut-out: ${asset.cutout_method === "vision" ? "Apple Vision" : asset.cutout_method}` : ""}
        </p>
        <div className="flex flex-wrap gap-2">
          {dirty && (
            <Button size="sm" loading={busy === "save"} disabled={locked || !name.trim() || look.trim().length < 3}
              onClick={() => run("save", async () => { await api.updateArt(asset.id, { name: name.trim(), look: look.trim() }); await refresh(); }, "Saved")}
              icon={<Save className="h-3.5 w-3.5" />}>Save</Button>
          )}
          <Button size="sm" variant="secondary" disabled={locked || dirty} loading={busy === "redraw"} title={dirty ? "Save first" : "Draw a different take of the same look"}
            onClick={() => run("redraw", async () => { const { job } = await api.redrawArt(asset.id); trackJob(job); }, "Drawing a new take…")}
            icon={<RefreshCw className="h-3.5 w-3.5" />}>New take</Button>
          <Button size="sm" variant="secondary" disabled={locked} loading={busy === "upload"} onClick={() => file.current?.click()}
            icon={<Upload className="h-3.5 w-3.5" />}>Use my picture</Button>
          <Button size="sm" variant="ghost" disabled={locked} title="Remove" loading={busy === "delete"}
            onClick={() => {
              if (!window.confirm(`Remove ${asset.name}? Scenes that use it will no longer show it.`)) return;
              run("delete", async () => { await api.deleteArt(asset.id); await refresh(); }, "Removed");
            }}
            icon={<Trash2 className="h-3.5 w-3.5" />} />
          <input ref={file} type="file" accept="image/*" className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) run("upload", async () => setProject(await api.uploadArt(asset.id, f)), "Picture uploaded");
            }} />
        </div>
      </div>
    </div>
  );
}

export default function ArtPage() {
  const { project, liveJob, trackJob, refresh } = useProject();
  const { health } = useHealth(60000);
  const options = useOptions();
  const toast = useToast();
  const locked = isActive(liveJob);
  const [addOpen, setAddOpen] = useState(false);
  const [draft, setDraft] = useState<{ kind: "character" | "place"; name: string; look: string }>({ kind: "character", name: "", look: "" });
  const [busy, setBusy] = useState<string | null>(null);
  const characters = project.art.filter((a) => a.kind === "character");
  const places = project.art.filter((a) => a.kind === "place");
  const pending = project.art.filter((a) => a.status !== "ready").length;
  const style = options?.animation.art_styles.find((s) => s.id === project.animation.art_style)?.label ?? project.animation.art_style;

  async function run(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key);
    try {
      await fn();
      if (ok) toast(ok);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }

  if (project.video_mode !== "animated") {
    return <EmptyState icon={<Palette className="h-10 w-10" />} title="This video uses stock footage">Switch it to Animated under Voice & Audio → Look & output to draw characters and places.</EmptyState>;
  }

  return (
    <div className="space-y-6 pb-16">
      {health && !health.animation.image.ok && (
        <Alert tone="warning" title="The image model is not ready">{health.animation.image.message}</Alert>
      )}
      <Card title="Characters & places" subtitle={`Drawn once in the ${style} style and reused in every scene, so they look the same throughout.`}
        actions={
          <>
            <Button size="sm" variant="secondary" disabled={locked} onClick={() => setAddOpen(true)} icon={<Plus className="h-4 w-4" />}>Add</Button>
            <Button size="sm" variant="secondary" disabled={locked} loading={busy === "recast"}
              onClick={() => {
                if (!window.confirm("Ask the AI for a new cast and new scene directions? Characters and places it keeps are not redrawn.")) return;
                run("recast", async () => { const { job } = await api.recast(project.id); trackJob(job); }, "Re-casting…");
              }}
              icon={<Users className="h-4 w-4" />}>Re-cast with AI</Button>
            <Button size="sm" disabled={locked || pending === 0} loading={busy === "draw"}
              onClick={() => run("draw", async () => { const { job } = await api.drawArt(project.id); trackJob(job); }, "Drawing…")}
              icon={<Sparkles className="h-4 w-4" />}>{pending ? `Draw ${pending} missing` : "All drawn"}</Button>
          </>
        }>
        {project.art.length === 0 ? (
          <p className="text-sm text-zinc-400">Nothing cast yet. It happens when the script and scenes are generated.</p>
        ) : (
          <p className="text-xs text-zinc-500">
            Tip: “New take” draws the same description again with a different seed. To change what a character looks like, edit the look and save.
          </p>
        )}
      </Card>

      {characters.length > 0 && (
        <section>
          <h2 className="mb-3 text-sm font-semibold text-zinc-300">Characters</h2>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {characters.map((a) => <ArtCard key={`${a.id}:${a.updated_at}`} asset={a} project={project} locked={locked} />)}
          </div>
        </section>
      )}
      {places.length > 0 && (
        <section>
          <h2 className="mb-3 text-sm font-semibold text-zinc-300">Places</h2>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {places.map((a) => <ArtCard key={`${a.id}:${a.updated_at}`} asset={a} project={project} locked={locked} />)}
          </div>
        </section>
      )}

      <Modal open={addOpen} onClose={() => setAddOpen(false)} title="Add a character or place"
        footer={<><Button variant="ghost" onClick={() => setAddOpen(false)}>Cancel</Button>
          <Button loading={busy === "add"} disabled={!draft.name.trim() || draft.look.trim().length < 3} icon={<ImagePlus className="h-4 w-4" />}
            onClick={() => run("add", async () => {
              await api.addArt(project.id, { kind: draft.kind, name: draft.name.trim(), look: draft.look.trim() });
              await refresh();
              setAddOpen(false);
              setDraft({ kind: draft.kind, name: "", look: "" });
            }, "Added. Put it in a scene on the Scenes page, then draw it.")}>Add</Button></>}>
        <div className="space-y-3">
          <Segmented value={draft.kind} onChange={(kind) => setDraft({ ...draft, kind })}
            options={[{ value: "character", label: "Character" }, { value: "place", label: "Place" }]} />
          <Field label="Name"><Input autoFocus value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
          <Field label="Look" hint={draft.kind === "character" ? "Age, build, clothing, colours, distinctive features." : "Landscape or interior, era, lighting. No people."}>
            <Textarea rows={3} value={draft.look} onChange={(e) => setDraft({ ...draft, look: e.target.value })} />
          </Field>
        </div>
      </Modal>
    </div>
  );
}
