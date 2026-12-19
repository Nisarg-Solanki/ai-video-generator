"use client";

import clsx from "clsx";
import { FileText, RefreshCw, Save, Wand2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { isActive } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, EmptyState, Field, Input, Textarea } from "@/components/ui";
import { api, formatDuration, wordCount } from "@/lib/api";
import type { Project } from "@/lib/types";

const ROLE_LABEL = { hook: "Hook", body: "Body", conclusion: "Conclusion" } as const;

function initialDraft(project: Project) {
  return {
    title: project.title,
    cta: project.script?.call_to_action ?? project.call_to_action ?? "",
    narrations: Object.fromEntries(project.scenes.map((s) => [s.id, s.narration])) as Record<string, string>,
  };
}

function ScriptEditor({ project }: { project: Project }) {
  const { setProject, trackJob, liveJob } = useProject();
  const router = useRouter();
  const toast = useToast();
  const [draft, setDraft] = useState(() => initialDraft(project));
  const [busy, setBusy] = useState<string | null>(null);
  const locked = isActive(liveJob);

  const wps = project.script?.words_per_second ?? 2.6;
  const target = project.script?.target_words ?? Math.round(project.duration_target * wps * 0.85);
  const totalWords = useMemo(() => Object.values(draft.narrations).reduce((n, t) => n + wordCount(t), 0), [draft.narrations]);
  const dirty =
    draft.title !== project.title ||
    draft.cta !== (project.script?.call_to_action ?? project.call_to_action ?? "") ||
    project.scenes.some((s) => (draft.narrations[s.id] ?? "") !== s.narration);
  const ratio = totalWords / Math.max(1, target);
  // spoken length: real audio where the text is unchanged, otherwise the calibrated rate (incl. any tempo fit)
  const spokenWps = wps * (project.render_settings.fit_tempo ?? 1);
  const spoken = (sceneId: string, text: string) => {
    const scene = project.scenes.find((x) => x.id === sceneId);
    return scene?.audio && text === scene.narration ? scene.audio.duration : wordCount(text) / spokenWps;
  };
  const totalSpoken = project.scenes.reduce((sum, x) => sum + spoken(x.id, draft.narrations[x.id] ?? ""), 0);

  async function save() {
    const empty = project.scenes.find((s) => !draft.narrations[s.id]?.trim());
    if (empty) {
      toast(`Scene ${empty.number} has no narration`, "error");
      return;
    }
    setBusy("save");
    try {
      const p = await api.saveScript(project.id, {
        title: draft.title,
        call_to_action: draft.cta,
        scenes: project.scenes.map((s) => ({ id: s.id, narration: draft.narrations[s.id] })),
      });
      setProject(p);
      toast("Script saved. Re-render to hear the changes.");
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }

  async function startJob(name: string, confirmText: string, fn: () => ReturnType<typeof api.generateScript>) {
    if (!window.confirm(confirmText)) return;
    setBusy(name);
    try {
      const { job } = await fn();
      trackJob(job);
      router.push(`/projects/${project.id}/progress`);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
      setBusy(null);
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
      <div className="space-y-4">
        {locked && <Alert tone="info">A job is running for this project. Editing is disabled until it finishes.</Alert>}
        <Card>
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Video title" hint="Shown on the intro card.">
              <Input value={draft.title} disabled={locked} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
            </Field>
            <Field label="Call to action" hint="Shown on the outro card. Leave empty for none.">
              <Input value={draft.cta} disabled={locked} onChange={(e) => setDraft({ ...draft, cta: e.target.value })} />
            </Field>
          </div>
        </Card>
        {project.scenes.map((s) => {
          const text = draft.narrations[s.id] ?? "";
          const words = wordCount(text);
          return (
            <Card key={s.id}
              title={<span className="flex items-center gap-2">Scene {s.number} <span className="font-normal text-zinc-400">· {s.title}</span></span>}
              actions={<Badge tone={s.role === "body" ? "neutral" : "brand"}>{ROLE_LABEL[s.role] ?? s.role}</Badge>}>
              <Textarea rows={Math.min(8, Math.max(3, Math.ceil(text.length / 90)))} value={text} disabled={locked}
                onChange={(e) => setDraft({ ...draft, narrations: { ...draft.narrations, [s.id]: e.target.value } })} />
              <div className="mt-1.5 flex justify-between text-xs text-zinc-500">
                <span>{words} words · {s.audio && text === s.narration ? "" : "≈ "}{spoken(s.id, text).toFixed(1)}s spoken</span>
                {text !== s.narration && <span className="text-amber-300">edited</span>}
              </div>
            </Card>
          );
        })}
      </div>

      <div className="space-y-4 lg:sticky lg:top-6 lg:self-start">
        <Card title="Length">
          <div className="flex items-baseline justify-between">
            <span className="text-2xl font-semibold tabular-nums text-white">{totalWords}</span>
            <span className="text-sm text-zinc-400">of ~{target} words</span>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-zinc-800">
            <div className={clsx("h-full rounded-full", ratio > 1.2 || ratio < 0.8 ? "bg-amber-500" : "bg-emerald-500")}
              style={{ width: `${Math.min(100, ratio * 100)}%` }} />
          </div>
          <p className="mt-2 text-xs text-zinc-400">
            ≈ {formatDuration(totalSpoken)} of narration for a {formatDuration(project.duration_target)} video (plus intro, outro and pauses).
            {ratio > 1.2 && " The script is long; the voice will be sped up slightly or the video will run over."}
            {ratio < 0.8 && " The script is short; scenes will be held longer or the video will be shorter."}
          </p>
        </Card>
        <Card>
          <div className="space-y-2">
            <Button className="w-full" onClick={save} disabled={!dirty || locked} loading={busy === "save"} icon={<Save className="h-4 w-4" />}>
              Save script
            </Button>
            <Button className="w-full" variant="secondary" disabled={locked} loading={busy === "replan"} icon={<RefreshCw className="h-4 w-4" />}
              onClick={() => startJob("replan", "Re-plan visuals for every scene? Keywords, overlays and media are chosen again from the current narration.", () => api.replanScenes(project.id))}>
              Re-plan visuals
            </Button>
            <Button className="w-full" variant="ghost" disabled={locked} loading={busy === "regen"} icon={<Wand2 className="h-4 w-4" />}
              onClick={() => startJob("regen", "Write a completely new script? Your edits and scene choices will be replaced.", () => api.generateScript(project.id, true))}>
              Write a new script
            </Button>
          </div>
          {dirty && <p className="mt-3 text-xs text-amber-300">Unsaved changes</p>}
        </Card>
      </div>
    </div>
  );
}

export default function ScriptPage() {
  const { project, liveJob } = useProject();
  if (!project.scenes.length) {
    return (
      <EmptyState icon={<FileText className="h-10 w-10" />} title={isActive(liveJob) ? "The script is being written…" : "No script yet"}>
        {isActive(liveJob) ? "It appears here as soon as the scenes are planned." : "Generate one from the Progress tab."}
      </EmptyState>
    );
  }
  // remount the editor when the server-side script changes (e.g. after regeneration)
  const key = project.scenes.map((s) => `${s.id}:${s.updated_at}`).join("|");
  return <ScriptEditor key={key} project={project} />;
}
