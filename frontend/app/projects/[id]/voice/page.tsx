"use client";

import { Mic, Pause, Play, Save, Upload } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { isActive } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { useToast } from "@/components/toast";
import { Alert, Button, Card, Checkbox, Field, Input, Modal, PageLoader, Segmented, Select, Toggle } from "@/components/ui";
import { groupVoices, VoicePreviewButton } from "@/components/voice-bits";
import { api, formatDuration } from "@/lib/api";
import { useOptions } from "@/lib/hooks";
import type { AspectRatio, CaptionStyle, MusicTrack, Options, Project, VideoMode } from "@/lib/types";

type Draft = {
  language: string;
  voice_id: string;
  speech_rate: number;
  auto_fit_duration: boolean;
  music_track: string;
  music_volume: number;
  captions_enabled: boolean;
  caption_style: Partial<CaptionStyle>;
  include_intro: boolean;
  include_outro: boolean;
  call_to_action: string;
  style: string;
  aspect_ratio: AspectRatio;
  resolution: number;
  fps: number;
  video_mode: VideoMode;
  art_style: string;
  intensity: string;
};

function toDraft(p: Project, defaults: CaptionStyle): Draft {
  return {
    language: p.language,
    voice_id: p.voice_id,
    speech_rate: p.speech_rate,
    auto_fit_duration: p.auto_fit_duration,
    music_track: p.music_track ?? "none",
    music_volume: p.music_volume,
    captions_enabled: p.captions_enabled,
    caption_style: { ...defaults, ...p.caption_style },
    include_intro: p.include_intro,
    include_outro: p.include_outro,
    call_to_action: p.script?.call_to_action ?? p.call_to_action ?? "",
    style: p.style,
    aspect_ratio: p.aspect_ratio,
    resolution: p.render_settings.resolution ?? 0,
    fps: p.render_settings.fps ?? 0,
    video_mode: p.video_mode ?? "traditional",
    art_style: p.animation?.art_style ?? "painterly",
    intensity: p.animation?.intensity ?? "balanced",
  };
}

function TrackPlayer({ track }: { track: MusicTrack }) {
  const ref = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  return (
    <>
      <audio ref={ref} src={track.url ?? undefined} onEnded={() => setPlaying(false)} onPause={() => setPlaying(false)} onPlay={() => setPlaying(true)} preload="none" />
      <button type="button" onClick={() => (playing ? ref.current?.pause() : ref.current?.play())}
        className="flex h-7 w-7 items-center justify-center rounded-full bg-zinc-800 text-zinc-200 hover:bg-zinc-700" aria-label={playing ? "Pause" : "Play"}>
        {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
      </button>
    </>
  );
}

function MusicUpload({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (id: string) => void }) {
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [license, setLicense] = useState("");
  const [author, setAuthor] = useState("");
  const [mood, setMood] = useState("");
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState(false);
  async function submit() {
    if (!file) return;
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("title", title);
    form.append("license", license);
    form.append("author", author);
    form.append("mood", mood);
    form.append("confirm_rights", String(rights));
    try {
      const { id } = await api.uploadMusic(form);
      toast("Track added to the music library");
      onDone(id);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal open={open} onClose={onClose} title="Add a music track"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={submit} loading={busy} disabled={!file || !license.trim() || !rights}>Upload</Button></>}>
      <div className="space-y-3">
        <Field label="Audio file" hint="MP3, WAV, M4A, AAC, OGG or FLAC">
          <input type="file" accept="audio/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="block w-full text-sm text-zinc-300 file:mr-3 file:rounded-md file:border-0 file:bg-zinc-800 file:px-3 file:py-1.5 file:text-zinc-100" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
          <Field label="Mood" hint="e.g. calm, upbeat, dark"><Input value={mood} onChange={(e) => setMood(e.target.value)} /></Field>
          <Field label="License *" hint="CC0, CC BY 4.0, Pixabay License, purchased…"><Input value={license} onChange={(e) => setLicense(e.target.value)} /></Field>
          <Field label="Author"><Input value={author} onChange={(e) => setAuthor(e.target.value)} /></Field>
        </div>
        <Checkbox checked={rights} onChange={setRights} label="I have the rights to use this track in my videos"
          description="Do not upload copyrighted music without a license that allows it." />
      </div>
    </Modal>
  );
}

function VoiceSettings({ project, options }: { project: Project; options: Options }) {
  const { setProject, trackJob, liveJob } = useProject();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(() => toDraft(project, options.caption_defaults));
  const [music, setMusic] = useState(options.music);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const locked = isActive(liveJob);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));
  const cap = (k: keyof CaptionStyle, v: unknown) => setDraft((d) => ({ ...d, caption_style: { ...d.caption_style, [k]: v } }));

  const voices = useMemo(() => groupVoices(options.voices, draft.language), [options.voices, draft.language]);
  const allVoices = [...voices.piper, ...voices.system];
  const voiceMissing = !allVoices.some((v) => v.id === draft.voice_id);
  const sample = project.scenes[0]?.narration.split(/(?<=[.!?])\s/)[0] ?? "";
  const original = toDraft(project, options.caption_defaults);
  const dirty = JSON.stringify(original) !== JSON.stringify(draft);
  const audioCount = project.scenes.filter((s) => s.audio).length;

  async function save() {
    if (voiceMissing) {
      toast("Choose a voice for the selected language", "error");
      return;
    }
    if (draft.video_mode !== original.video_mode) {
      const msg = draft.video_mode === "animated"
        ? "Switch to Animated? Automatically picked stock footage is removed (your own uploads stay). Characters and places are drawn on the next render, which takes a few minutes."
        : "Switch back to stock footage? The drawn characters, places and scene directions are deleted. Stock footage is searched on the next render.";
      if (!window.confirm(msg)) return;
    }
    setBusy("save");
    try {
      const body: Record<string, unknown> = {};
      for (const k of Object.keys(draft) as (keyof Draft)[]) {
        if (JSON.stringify(draft[k]) !== JSON.stringify(original[k])) body[k] = draft[k];
      }
      if ("resolution" in body) body.resolution = draft.resolution || null;
      if ("fps" in body) body.fps = draft.fps || null;
      delete body.art_style;
      delete body.intensity;
      if (draft.video_mode === "animated" && (draft.art_style !== original.art_style || draft.intensity !== original.intensity)) {
        body.animation = { art_style: draft.art_style, intensity: draft.intensity };
      }
      setProject(await api.updateProject(project.id, body));
      toast("Saved. Changes apply on the next render.");
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }

  async function regenerateVoices() {
    setBusy("voices");
    try {
      if (dirty) setProject(await api.updateProject(project.id, { voice_id: draft.voice_id, speech_rate: draft.speech_rate, language: draft.language }));
      const { job } = await api.generateVoice(project.id);
      trackJob(job);
      toast("Generating voice-overs…");
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-5 pb-20">
      {locked && <Alert tone="info">A job is running for this project. Settings can be changed when it finishes.</Alert>}
      <div className="grid gap-5 xl:grid-cols-2">
        <Card title="Narration voice" subtitle="Changing the language does not translate an existing script; write a new script afterwards.">
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Language">
                <Select value={draft.language} disabled={locked} onChange={(e) => set("language", e.target.value)}>
                  {options.languages.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
                </Select>
              </Field>
              <Field label={`Speed · ${draft.speech_rate.toFixed(2)}×`}>
                <input type="range" min={0.75} max={1.3} step={0.05} value={draft.speech_rate} disabled={locked}
                  onChange={(e) => set("speech_rate", Number(e.target.value))} className="mt-2 w-full" />
              </Field>
            </div>
            <Field label="Voice">
              <div className="flex gap-2">
                <Select aria-label="Voice" value={voiceMissing ? "" : draft.voice_id} disabled={locked} onChange={(e) => set("voice_id", e.target.value)} className="flex-1">
                  {voiceMissing && <option value="">Choose a voice…</option>}
                  {voices.piper.length > 0 && (
                    <optgroup label="Neural voices (Piper)">
                      {voices.piper.map((v) => <option key={v.id} value={v.id}>{v.name} — {v.language_name}{v.gender ? `, ${v.gender}` : ""}</option>)}
                    </optgroup>
                  )}
                  {voices.system.length > 0 && (
                    <optgroup label="macOS system voices">
                      {voices.system.map((v) => <option key={v.id} value={v.id}>{v.name} ({v.language})</option>)}
                    </optgroup>
                  )}
                </Select>
                <VoicePreviewButton voiceId={voiceMissing ? "" : draft.voice_id} rate={draft.speech_rate} text={sample} />
              </div>
            </Field>
            {!voices.piper.length && <p className="text-xs text-amber-300">No neural voice installed for this language — install one in Settings → Voices.</p>}
            <Toggle checked={draft.auto_fit_duration} disabled={locked} onChange={(v) => set("auto_fit_duration", v)}
              label="Fit to target duration" description="Slightly speeds up or slows down the narration (0.85–1.2×) and holds scenes so the video lands near its target length." />
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2.5">
              <span className="text-xs text-zinc-400">{audioCount}/{project.scenes.length} scenes have a voice-over</span>
              <Button size="sm" variant="secondary" disabled={locked || !project.scenes.length} loading={busy === "voices"} onClick={regenerateVoices} icon={<Mic className="h-3.5 w-3.5" />}>
                Generate all voice-overs
              </Button>
            </div>
          </div>
        </Card>

        <Card title="Background music" actions={<Button size="sm" variant="ghost" onClick={() => setUploadOpen(true)} icon={<Upload className="h-3.5 w-3.5" />}>Add track</Button>}>
          <div className="space-y-1">
            {[{ id: "auto", title: "Auto", mood: "picked to match the visual style" }, { id: "none", title: "No music", mood: "" }].map((t) => (
              <label key={t.id} className="flex cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-zinc-800/60">
                <input type="radio" name="music" checked={draft.music_track === t.id} disabled={locked} onChange={() => set("music_track", t.id)} className="accent-brand-600" />
                <span className="text-sm text-zinc-100">{t.title}</span>
                <span className="text-xs text-zinc-500">{t.mood}</span>
              </label>
            ))}
            {music.map((t) => (
              <div key={t.id} className="flex items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-zinc-800/60">
                <input type="radio" name="music" id={`m-${t.id}`} checked={draft.music_track === t.id} disabled={locked} onChange={() => set("music_track", t.id)} className="accent-brand-600" />
                <label htmlFor={`m-${t.id}`} className="min-w-0 flex-1 cursor-pointer">
                  <span className="block truncate text-sm text-zinc-100">{t.title}</span>
                  <span className="block truncate text-[11px] text-zinc-500">{[t.mood, formatDuration(t.duration), t.license, t.author].filter(Boolean).join(" · ")}</span>
                </label>
                <TrackPlayer track={t} />
              </div>
            ))}
          </div>
          <Field label={`Volume · ${Math.round(draft.music_volume * 100)}%`} hint="Lowered automatically while the narrator speaks." className="mt-4">
            <input type="range" min={0} max={0.6} step={0.02} value={draft.music_volume} disabled={locked || draft.music_track === "none"}
              onChange={(e) => set("music_volume", Number(e.target.value))} className="w-full" />
          </Field>
        </Card>

        <Card title="Captions">
          <div className="space-y-4">
            <Toggle checked={draft.captions_enabled} disabled={locked} onChange={(v) => set("captions_enabled", v)}
              label="Burn captions into the video" description="An .srt file and a soft subtitle track are always included." />
            {draft.captions_enabled && (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Style">
                  <Segmented value={draft.caption_style.mode ?? "phrase"} onChange={(v) => cap("mode", v)}
                    options={[{ value: "phrase", label: "Phrases" }, { value: "word", label: "Word highlight" }]} />
                </Field>
                <Field label="Position">
                  <Segmented value={draft.caption_style.position ?? "bottom"} onChange={(v) => cap("position", v)}
                    options={[{ value: "top", label: "Top" }, { value: "center", label: "Center" }, { value: "bottom", label: "Bottom" }]} />
                </Field>
                <Field label={`Size · ${Math.round((draft.caption_style.size ?? 1) * 100)}%`}>
                  <input type="range" min={0.6} max={1.6} step={0.05} value={draft.caption_style.size ?? 1} onChange={(e) => cap("size", Number(e.target.value))} className="w-full" />
                </Field>
                <Field label="Highlight colour" hint="Used for the active word. Empty = style default.">
                  <div className="flex gap-2">
                    <input type="color" value={draft.caption_style.highlight || "#facc15"} onChange={(e) => cap("highlight", e.target.value)} className="h-9 w-12 cursor-pointer rounded border border-zinc-700 bg-zinc-950" />
                    {draft.caption_style.highlight && <Button size="sm" variant="ghost" onClick={() => cap("highlight", "")}>Reset</Button>}
                  </div>
                </Field>
                <Checkbox checked={draft.caption_style.box ?? true} onChange={(v) => cap("box", v)} label="Background box" />
                <Checkbox checked={!!draft.caption_style.uppercase} onChange={(v) => cap("uppercase", v)} label="UPPERCASE" />
              </div>
            )}
          </div>
        </Card>

        <Card title="Look & output">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Video type" className="sm:col-span-2"
              hint={draft.video_mode === "animated" ? "Drawn characters and places, moved with camera, parallax and effects." : "Stock photos and clips with slow camera moves."}>
              <Segmented value={draft.video_mode} onChange={(v) => !locked && set("video_mode", v)}
                options={[{ value: "traditional", label: "Stock footage" }, { value: "animated", label: "Animated" }]} />
            </Field>
            {draft.video_mode === "animated" && (
              <>
                <Field label="Art style" hint={draft.art_style !== original.art_style && project.art.length ? "Characters and places are redrawn in the new style on the next render." : undefined}>
                  <Select value={draft.art_style} disabled={locked} onChange={(e) => set("art_style", e.target.value)}>
                    {options.animation.art_styles.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
                  </Select>
                </Field>
                <Field label="Motion">
                  <Segmented value={draft.intensity} onChange={(v) => !locked && set("intensity", v)}
                    options={options.animation.intensities.map((i) => ({ value: i.id, label: i.label }))} />
                </Field>
              </>
            )}
            <Field label={draft.video_mode === "animated" ? "Colour & caption style" : "Visual style"}>
              <Select value={draft.style} disabled={locked} onChange={(e) => set("style", e.target.value)}>
                {options.styles.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
              </Select>
            </Field>
            <Field label="Aspect ratio" hint={draft.aspect_ratio !== project.aspect_ratio ? "Media was chosen for the old shape; check the crops." : undefined}>
              <Select value={draft.aspect_ratio} disabled={locked} onChange={(e) => set("aspect_ratio", e.target.value as AspectRatio)}>
                {options.aspect_ratios.map((a) => <option key={a.id} value={a.id}>{a.id} — {a.label}</option>)}
              </Select>
            </Field>
            <Field label="Resolution" hint="Short side in pixels. Higher = slower render.">
              <Select value={draft.resolution} disabled={locked} onChange={(e) => set("resolution", Number(e.target.value))}>
                <option value={0}>Default (Settings)</option>
                {options.resolutions.map((r) => <option key={r} value={r}>{r}p</option>)}
              </Select>
            </Field>
            <Field label="Frame rate">
              <Select value={draft.fps} disabled={locked} onChange={(e) => set("fps", Number(e.target.value))}>
                <option value={0}>Default (Settings)</option>
                {[24, 25, 30].map((f) => <option key={f} value={f}>{f} fps</option>)}
              </Select>
            </Field>
            <Toggle checked={draft.include_intro} disabled={locked} onChange={(v) => set("include_intro", v)} label="Intro title card" />
            <Toggle checked={draft.include_outro} disabled={locked} onChange={(v) => set("include_outro", v)} label="Outro card" />
            <Field label="Call to action (outro)" className="sm:col-span-2">
              <Input value={draft.call_to_action} disabled={locked || !draft.include_outro} onChange={(e) => set("call_to_action", e.target.value)} placeholder="Follow for more" />
            </Field>
          </div>
        </Card>
      </div>

      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-zinc-800 bg-zinc-950/90 backdrop-blur md:left-60">
        <div className="mx-auto flex max-w-7xl items-center justify-end gap-3 px-4 py-3 sm:px-6 lg:px-8">
          {dirty && <span className="text-xs text-amber-300">Unsaved changes</span>}
          {dirty && <Button variant="ghost" onClick={() => setDraft(original)}>Discard</Button>}
          <Button onClick={save} disabled={!dirty || locked} loading={busy === "save"} icon={<Save className="h-4 w-4" />}>Save settings</Button>
        </div>
      </div>

      <MusicUpload open={uploadOpen} onClose={() => setUploadOpen(false)}
        onDone={async (id) => {
          setUploadOpen(false);
          setMusic(await api.options().then((o) => o.music));
          set("music_track", id);
        }} />
    </div>
  );
}

export default function VoicePage() {
  const { project } = useProject();
  const options = useOptions();
  if (!options) return <PageLoader />;
  return <VoiceSettings key={project.updated_at} project={project} options={options} />;
}

