"use client";

import clsx from "clsx";
import { Clapperboard, ChevronDown, Film, FileText, Lightbulb, Sparkles, Wand2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState, type ReactNode } from "react";
import { useToast } from "@/components/toast";
import { groupVoices, VoicePreviewButton } from "@/components/voice-bits";
import { Alert, Button, Card, Field, Input, PageHeader, PageLoader, Segmented, Select, Textarea, Toggle } from "@/components/ui";
import { api, ApiError, wordCount } from "@/lib/api";
import { useHealth, useOptions } from "@/lib/hooks";
import type { AspectRatio, VideoMode } from "@/lib/types";

function ChoiceCard({ selected, onClick, children, className }: { selected: boolean; onClick: () => void; children: ReactNode; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={clsx(
        "rounded-xl border p-3 text-left transition-all",
        selected ? "border-brand-500 bg-brand-500/10 ring-1 ring-brand-500" : "border-zinc-800 bg-zinc-950/50 hover:border-zinc-600",
        className,
      )}
    >
      {children}
    </button>
  );
}

const SHAPES: Record<AspectRatio, string> = { "9:16": "h-12 w-7", "16:9": "h-7 w-12", "1:1": "h-10 w-10" };

export default function CreatePage() {
  return (
    <Suspense fallback={<PageLoader />}>
      <CreateForm />
    </Suspense>
  );
}

function CreateForm() {
  const router = useRouter();
  const params = useSearchParams();
  const toast = useToast();
  const options = useOptions();
  const { health } = useHealth(60000);
  const [videoMode, setVideoMode] = useState<VideoMode>(() => (params.get("mode") === "animated" ? "animated" : "traditional"));
  const [chosenArtStyle, setArtStyle] = useState("");
  const [intensity, setIntensity] = useState("balanced");
  const [mode, setMode] = useState<"topic" | "script">("topic");
  const [topic, setTopic] = useState(() => params.get("topic") ?? "");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [reference, setReference] = useState("");
  const [showReference, setShowReference] = useState(false);
  const [script, setScript] = useState("");
  const [duration, setDuration] = useState(60);
  const [aspect, setAspect] = useState<AspectRatio>("9:16");
  const [style, setStyle] = useState("cinematic");
  const [language, setLanguage] = useState("en");
  const [chosenVoice, setVoiceId] = useState("");
  const [rate, setRate] = useState(0.95);
  const [music, setMusic] = useState("auto");
  const [musicVolume, setMusicVolume] = useState(0.22);
  const [captions, setCaptions] = useState(true);
  const [captionMode, setCaptionMode] = useState<"phrase" | "word">("phrase");
  const [captionPos, setCaptionPos] = useState<"bottom" | "center" | "top">("bottom");
  const [cta, setCta] = useState("");
  const [review, setReview] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const voices = useMemo(() => groupVoices(options?.voices ?? [], language), [options, language]);
  // keep the user's pick while it fits the language, otherwise fall back to the default voice
  const allVoices = [...voices.piper, ...voices.system];
  const voiceId = allVoices.some((v) => v.id === chosenVoice)
    ? chosenVoice
    : (allVoices.find((v) => v.id === options?.default_voice) ?? voices.piper[0] ?? voices.system[0])?.id ?? "";

  const artStyle = chosenArtStyle || options?.animation.default_art_style || "painterly";
  const animated = videoMode === "animated";
  const scriptWords = wordCount(script);
  const canSubmit = (mode === "topic" ? topic.trim().length > 2 : scriptWords >= 15) && !!voiceId;

  async function submit() {
    setSubmitting(true);
    setError(null);
    try {
      const { project } = await api.createProject({
        input_mode: mode,
        topic: mode === "topic" ? topic.trim() : title.trim(),
        title: mode === "script" ? title.trim() : "",
        description,
        reference_text: reference,
        user_script: mode === "script" ? script : "",
        duration_target: duration,
        aspect_ratio: aspect,
        style,
        language,
        voice_id: voiceId,
        speech_rate: rate,
        music_track: music,
        music_volume: musicVolume,
        captions_enabled: captions,
        caption_style: { mode: captionMode, position: captionPos },
        call_to_action: cta,
        auto_render: !review,
        video_mode: videoMode,
        animation: { art_style: artStyle, intensity },
        start: true,
      });
      toast("Project created — generation started");
      router.push(`/projects/${project.id}/progress`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setSubmitting(false);
    }
  }

  if (!options) return <PageLoader label="Loading options…" />;

  return (
    <div className="pb-24">
      <PageHeader title="Create a new video" subtitle="Describe the idea, pick a format and voice. You can edit every scene afterwards." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-6">
          <Card title="1 · Your idea" actions={
            <Segmented value={mode} onChange={setMode} options={[
              { value: "topic", label: <span className="flex items-center gap-1.5"><Lightbulb className="h-3.5 w-3.5" />Topic</span> },
              { value: "script", label: <span className="flex items-center gap-1.5"><FileText className="h-3.5 w-3.5" />I have a script</span> },
            ]} />
          }>
            {mode === "topic" ? (
              <div className="space-y-4">
                <Field label="Topic">
                  <Input autoFocus value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. Why do cats purr?" className="h-11 text-base" />
                </Field>
                <Field label="Details (optional)" hint="Audience, angle, tone, facts to include…">
                  <Textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="A light-hearted explainer for curious teenagers, mention the healing frequency theory." />
                </Field>
                <button type="button" onClick={() => setShowReference((s) => !s)} className="flex items-center gap-1 text-xs font-medium text-brand-300 hover:text-brand-200">
                  <ChevronDown className={clsx("h-3.5 w-3.5 transition-transform", showReference && "rotate-180")} />
                  Reference material (optional)
                </button>
                {showReference && (
                  <Field label="Reference text" hint="Paste an article or notes; the script will be based on these facts.">
                    <Textarea rows={6} value={reference} onChange={(e) => setReference(e.target.value)} />
                  </Field>
                )}
              </div>
            ) : (
              <div className="space-y-4">
                <Field label="Video title">
                  <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="How Volcanoes Work" />
                </Field>
                <Field label="Narration script" hint={`${scriptWords} words ≈ ${Math.round(scriptWords / 2.7)}s of narration. Separate scenes with blank lines, or let the app split it.`}>
                  <Textarea rows={10} value={script} onChange={(e) => setScript(e.target.value)} placeholder="Paste or write the narration…" />
                </Field>
              </div>
            )}
          </Card>

          <Card title="2 · Format">
            <Field label="Video type" className="mb-6">
              <div className="grid gap-2 sm:grid-cols-2">
                <ChoiceCard selected={!animated} onClick={() => setVideoMode("traditional")}>
                  <div className="flex items-center gap-2 text-sm font-medium text-white"><Film className="h-4 w-4" />Stock footage</div>
                  <div className="mt-0.5 text-xs leading-snug text-zinc-400">Real photos and video clips from free stock libraries, with camera moves.</div>
                </ChoiceCard>
                <ChoiceCard selected={animated} onClick={() => setVideoMode("animated")}>
                  <div className="flex items-center gap-2 text-sm font-medium text-white"><Clapperboard className="h-4 w-4" />Animated</div>
                  <div className="mt-0.5 text-xs leading-snug text-zinc-400">Characters and places drawn on this computer, brought to life with parallax, character motion and effects.</div>
                </ChoiceCard>
              </div>
            </Field>
            {animated && (
              <div className="mb-6 space-y-4 rounded-xl border border-zinc-800 bg-zinc-950/40 p-4">
                {health && !health.animation.image.ok && (
                  <Alert tone="warning" title="The image model is not ready">
                    {health.animation.image.message} Without it, scenes use stock pictures with animated effects, and no characters appear.
                  </Alert>
                )}
                <Field label="Art style" hint="Every character and place in this video is drawn in this style.">
                  <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                    {options.animation.art_styles.map((a) => (
                      <ChoiceCard key={a.id} selected={artStyle === a.id} onClick={() => setArtStyle(a.id)}>
                        <div className="text-sm font-medium text-white">{a.label}</div>
                        <div className="mt-0.5 text-xs leading-snug text-zinc-400">{a.description}</div>
                      </ChoiceCard>
                    ))}
                  </div>
                </Field>
                <Field label="Animation" hint="How far the camera travels, how much characters move, and how dense the effects are.">
                  <Segmented value={intensity} onChange={setIntensity} options={options.animation.intensities.map((i) => ({ value: i.id, label: i.label }))} />
                </Field>
                <p className="text-xs text-zinc-500">
                  Drawing takes about 30 seconds per character or place (usually 5–9 per video), plus a minute or two to load the model.
                </p>
              </div>
            )}
            <div className="grid gap-6 md:grid-cols-2">
              <Field label="Duration">
                <div className="grid grid-cols-2 gap-2">
                  {options.durations.map((d) => (
                    <ChoiceCard key={d.id} selected={duration === d.id} onClick={() => setDuration(d.id)}>
                      <div className="text-sm font-medium text-white">{d.label}</div>
                      <div className="text-xs text-zinc-400">{d.id === 60 ? "~6 scenes" : "~10 scenes"}</div>
                    </ChoiceCard>
                  ))}
                </div>
              </Field>
              <Field label="Aspect ratio">
                <div className="grid grid-cols-3 gap-2">
                  {options.aspect_ratios.map((a) => (
                    <ChoiceCard key={a.id} selected={aspect === a.id} onClick={() => setAspect(a.id)} className="flex flex-col items-center gap-2 py-3">
                      <span className={clsx("rounded-sm border-2", SHAPES[a.id], aspect === a.id ? "border-brand-400" : "border-zinc-500")} />
                      <span className="text-xs font-medium text-white">{a.id}</span>
                    </ChoiceCard>
                  ))}
                </div>
                <p className="mt-1.5 text-xs text-zinc-500">{options.aspect_ratios.find((a) => a.id === aspect)?.label}</p>
              </Field>
            </div>
          </Card>

          <Card title={animated ? "3 · Colour, captions & transitions" : "3 · Visual style"}>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {options.styles.map((s) => (
                <ChoiceCard key={s.id} selected={style === s.id} onClick={() => setStyle(s.id)}>
                  <div className="mb-2 flex h-10 overflow-hidden rounded-md">
                    {["bg1", "bg2", "accent"].map((k) => (
                      <span key={k} className="flex-1" style={{ background: s.palette[k] }} />
                    ))}
                  </div>
                  <div className="text-sm font-medium text-white">{s.label}</div>
                  <div className="mt-0.5 text-xs leading-snug text-zinc-400">{s.description}</div>
                </ChoiceCard>
              ))}
            </div>
          </Card>

          <Card title="4 · Narration">
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Language" hint="Script and narration are written in this language.">
                <Select value={language} onChange={(e) => setLanguage(e.target.value)}>
                  {options.languages.map((l) => (
                    <option key={l.id} value={l.id}>{l.label}</option>
                  ))}
                </Select>
              </Field>
              <Field label="Voice">
                <div className="flex gap-2">
                  <Select aria-label="Voice" value={voiceId} onChange={(e) => setVoiceId(e.target.value)} className="flex-1">
                    {!voices.piper.length && !voices.system.length && <option value="">No voice for this language</option>}
                    {voices.piper.length > 0 && (
                      <optgroup label="Neural voices (Piper)">
                        {voices.piper.map((v) => (
                          <option key={v.id} value={v.id}>{v.name} — {v.language_name}{v.gender ? `, ${v.gender}` : ""}</option>
                        ))}
                      </optgroup>
                    )}
                    {voices.system.length > 0 && (
                      <optgroup label="macOS system voices">
                        {voices.system.map((v) => (
                          <option key={v.id} value={v.id}>{v.name} ({v.language})</option>
                        ))}
                      </optgroup>
                    )}
                  </Select>
                  <VoicePreviewButton voiceId={voiceId} rate={rate} />
                </div>
              </Field>
              <Field label={`Speaking speed · ${rate.toFixed(2)}×`}>
                <input type="range" min={0.75} max={1.3} step={0.05} value={rate} onChange={(e) => setRate(Number(e.target.value))} className="w-full" />
              </Field>
              <Field label="Call to action (optional)" hint="Closing line, e.g. 'Subscribe for weekly science facts'">
                <Input value={cta} onChange={(e) => setCta(e.target.value)} />
              </Field>
            </div>
            {!voices.piper.length && (
              <p className="mt-3 text-xs text-amber-300">
                No neural voice installed for this language. Install one in Settings → Voices, or use a macOS system voice.
              </p>
            )}
          </Card>

          <Card title="5 · Music & captions">
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Background music" hint="Licensed local tracks only. Ducked automatically under the narration.">
                <Select value={music} onChange={(e) => setMusic(e.target.value)}>
                  <option value="auto">Auto — match the style</option>
                  <option value="none">No music</option>
                  {options.music.map((m) => (
                    <option key={m.id} value={m.id}>{m.title}{m.mood ? ` · ${m.mood}` : ""}</option>
                  ))}
                </Select>
              </Field>
              <Field label={`Music volume · ${Math.round(musicVolume * 100)}%`}>
                <input type="range" min={0} max={0.6} step={0.02} value={musicVolume} onChange={(e) => setMusicVolume(Number(e.target.value))} className="w-full" disabled={music === "none"} />
              </Field>
              <div className="md:col-span-2">
                <Toggle checked={captions} onChange={setCaptions} label="Burn-in captions" description="Also exported as an .srt file and a subtitle track." />
              </div>
              {captions && (
                <>
                  <Field label="Caption style">
                    <Segmented value={captionMode} onChange={setCaptionMode} options={[{ value: "phrase", label: "Phrases" }, { value: "word", label: "Word highlight" }]} />
                  </Field>
                  <Field label="Position">
                    <Segmented value={captionPos} onChange={setCaptionPos} options={[{ value: "top", label: "Top" }, { value: "center", label: "Center" }, { value: "bottom", label: "Bottom" }]} />
                  </Field>
                </>
              )}
            </div>
          </Card>
        </div>

        <div className="lg:sticky lg:top-6 lg:self-start">
          <Card title="Summary">
            <dl className="space-y-2 text-sm">
              {[
                ["Source", mode === "topic" ? topic || "—" : `${title || "Untitled"} (${scriptWords} words)`],
                ["Type", animated ? `Animated · ${options.animation.art_styles.find((a) => a.id === artStyle)?.label ?? artStyle}` : "Stock footage"],
                ["Length", duration === 60 ? "1 minute" : "2 minutes"],
                ["Format", aspect],
                ["Style", options.styles.find((s) => s.id === style)?.label],
                ["Voice", allVoices.find((v) => v.id === voiceId)?.name ?? "—"],
                ["Music", music === "auto" ? "Auto" : music === "none" ? "None" : options.music.find((m) => m.id === music)?.title],
                ["Captions", captions ? (captionMode === "word" ? "Word highlight" : "Phrases") : "Off"],
              ].map(([k, v]) => (
                <div key={k as string} className="flex justify-between gap-3">
                  <dt className="text-zinc-400">{k}</dt>
                  <dd className="truncate text-right text-zinc-100">{v}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-5 border-t border-zinc-800 pt-4">
              <Toggle checked={review} onChange={setReview} label="Review scenes before rendering"
                description={review ? "Script, scenes and media are prepared first; you render when ready." : "Generates the finished video in one go."} />
            </div>
            {error && <div className="mt-4"><Alert tone="danger">{error}</Alert></div>}
            <Button className="mt-5 w-full" size="lg" onClick={submit} loading={submitting} disabled={!canSubmit}
              icon={review ? <Wand2 className="h-4 w-4" /> : <Sparkles className="h-4 w-4" />}>
              {review ? "Generate script & scenes" : "Generate video"}
            </Button>
            <p className="mt-2 text-center text-xs text-zinc-500">
              {animated
                ? (review ? "Drawing the art usually takes 4–8 minutes." : "Usually 6–12 minutes, mostly drawing the art.")
                : (review ? "Usually under a minute." : `A ${duration / 60}-minute video usually takes 1–3 minutes.`)}
            </p>
          </Card>
        </div>
      </div>
    </div>
  );
}
