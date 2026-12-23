"use client";

import clsx from "clsx";
import { ArrowDown, ArrowUp, CheckCircle2, Download, ExternalLink, KeyRound, Plus, Save, Trash2, XCircle } from "lucide-react";
import { useMemo, useState } from "react";
import { useToast } from "@/components/toast";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, PageLoader, Select, Toggle } from "@/components/ui";
import { api } from "@/lib/api";
import { useAsync, useHealth } from "@/lib/hooks";
import type { SettingsValues, Voice } from "@/lib/types";

type TestResult = { ok: boolean; message: string };

function TestButton({ provider, label = "Test" }: { provider: string; label?: string }) {
  const [result, setResult] = useState<TestResult | null>(null);
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true);
    setResult(null);
    try {
      setResult(await api.testProvider(provider));
    } catch (e) {
      setResult({ ok: false, message: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex min-w-0 items-center gap-2">
      <Button size="sm" variant="secondary" onClick={run} loading={busy}>{label}</Button>
      {result && (
        <span className={clsx("flex min-w-0 items-center gap-1 text-xs", result.ok ? "text-emerald-300" : "text-red-300")}>
          {result.ok ? <CheckCircle2 className="h-3.5 w-3.5 shrink-0" /> : <XCircle className="h-3.5 w-3.5 shrink-0" />}
          <span className="truncate" title={result.message}>{result.message}</span>
        </span>
      )}
    </div>
  );
}

function SecretInput({ value, isSet, onChange, placeholder }: { value: string; isSet: boolean; onChange: (v: string) => void; placeholder?: string }) {
  return (
    <div className="relative">
      <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-zinc-500" />
      <Input type="password" autoComplete="off" value={value} placeholder={isSet ? "Saved — type to replace" : placeholder}
        onChange={(e) => onChange(e.target.value)} className="pl-9" />
    </div>
  );
}

const MEDIA_INFO: Record<string, { label: string; signup?: string; note: string }> = {
  pixabay: { label: "Pixabay", signup: "https://pixabay.com/api/docs/", note: "Free key. Images and videos under the Pixabay Content License. Recommended." },
  pexels: { label: "Pexels", signup: "https://www.pexels.com/api/", note: "Free key. Images and videos under the Pexels License. Optional." },
  openverse: { label: "Openverse", note: "No key needed. Openly licensed images (CC0 / CC BY / CC BY-SA, commercial use allowed); no videos. Attribution is added to the credits." },
};

function VoiceCatalog({ installed, onInstalled }: { installed: Set<string>; onInstalled: () => void }) {
  const toast = useToast();
  const catalog = useAsync(() => api.voiceCatalog(), []);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const list = useMemo(() => {
    const q = filter.toLowerCase();
    return (catalog.data ?? []).filter((v) => !q || `${v.name} ${v.language} ${v.language_name}`.toLowerCase().includes(q));
  }, [catalog.data, filter]);
  async function install(v: Voice) {
    setBusy(v.id);
    try {
      await api.installVoice(v.id);
      toast(`Installed ${v.name} (${v.language_name})`);
      onInstalled();
      catalog.refresh();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  }
  return (
    <div>
      <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by language or name (e.g. German, fr_FR)…" />
      {catalog.error && <div className="mt-3"><Alert tone="warning">{catalog.error}</Alert></div>}
      <div className="mt-3 max-h-80 overflow-y-auto rounded-lg border border-zinc-800">
        {catalog.loading && <div className="p-4 text-sm text-zinc-500">Loading the voice catalogue…</div>}
        <table className="w-full text-sm">
          <tbody>
            {list.map((v) => (
              <tr key={v.id} className="border-b border-zinc-800/60 last:border-0">
                <td className="px-3 py-2 text-zinc-100">{v.name}</td>
                <td className="px-3 py-2 text-xs text-zinc-400">{v.language_name} <span className="text-zinc-600">({v.language})</span></td>
                <td className="px-3 py-2 text-xs text-zinc-500">{v.quality}</td>
                <td className="px-3 py-2 text-right">
                  {installed.has(v.id) || v.installed ? (
                    <Badge tone="success">installed</Badge>
                  ) : (
                    <Button size="sm" variant="ghost" loading={busy === v.id} disabled={!!busy} onClick={() => install(v)} icon={<Download className="h-3.5 w-3.5" />}>Install</Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-zinc-500">Voices are downloaded once from the Piper project on Hugging Face (about 60 MB each) and run offline.</p>
    </div>
  );
}

function SettingsForm({ initial, paths, env, reload }: {
  initial: SettingsValues;
  paths: Record<string, string>;
  env: Record<string, string | number>;
  reload: () => void;
}) {
  const toast = useToast();
  const [values, setValues] = useState<SettingsValues>(initial);
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const voices = useAsync(() => api.voices(), []);
  const { health } = useHealth(30000);
  const [pron, setPron] = useState<[string, string][]>(() => Object.entries((initial.pronunciations as Record<string, string>) ?? {}));

  const v = <T extends string | number | boolean>(k: string) => values[k] as T;
  const set = (k: string, val: string | number | boolean) => setValues((s) => ({ ...s, [k]: val }));
  const order = String(values.media_provider_order ?? "pixabay,pexels,openverse").split(",").map((s) => s.trim()).filter(Boolean);
  for (const p of ["pixabay", "pexels", "openverse"]) if (!order.includes(p)) order.push(p);
  const moveProvider = (i: number, d: number) => {
    const o = [...order];
    [o[i], o[i + d]] = [o[i + d], o[i]];
    set("media_provider_order", o.join(","));
  };

  const pronObj = Object.fromEntries(pron.filter(([k, val]) => k.trim() && val.trim()).map(([k, val]) => [k.trim(), val.trim()]));
  const changed: SettingsValues = {};
  for (const [k, val] of Object.entries(values)) {
    if (k.endsWith("_set") || k === "pronunciations") continue;
    if (JSON.stringify(val) !== JSON.stringify(initial[k])) changed[k] = val;
  }
  for (const [k, val] of Object.entries(secrets)) if (val.trim()) changed[k] = val.trim();
  if (JSON.stringify(pronObj) !== JSON.stringify(initial.pronunciations)) changed.pronunciations = pronObj;
  const dirty = Object.keys(changed).length > 0;

  async function save() {
    setSaving(true);
    try {
      await api.saveSettings(changed);
      toast("Settings saved");
      setSecrets({});
      reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setSaving(false);
    }
  }

  async function clearSecret(key: string) {
    try {
      await api.saveSettings({ [key]: "" });
      toast("Key removed");
      reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    }
  }

  const noMedia = !v<boolean>("pixabay_api_key_set") && !v<boolean>("pexels_api_key_set") && !v<boolean>("openverse_enabled");
  const installedIds = new Set((voices.data ?? []).map((x) => x.id));
  const piperVoices = (voices.data ?? []).filter((x) => x.provider === "piper");

  return (
    <div className="space-y-6 pb-24">
      {noMedia && <Alert tone="danger" title="No stock media source is available">Add a free Pixabay key or enable Openverse, otherwise every scene falls back to a text card.</Alert>}

      <Card title="Stock media" subtitle="Providers are searched in this order. Results below the relevance threshold are never used automatically.">
        <div className="space-y-3">
          {order.map((name, i) => {
            const info = MEDIA_INFO[name];
            if (!info) return null;
            const enabledKey = `${name}_enabled`;
            const keyName = `${name}_api_key`;
            const needsKey = name !== "openverse";
            return (
              <div key={name} className="rounded-lg border border-zinc-800 bg-zinc-950/50 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <div className="flex flex-col">
                      <button className="text-zinc-500 hover:text-zinc-200 disabled:opacity-20" disabled={i === 0} onClick={() => moveProvider(i, -1)} aria-label="Move up"><ArrowUp className="h-3.5 w-3.5" /></button>
                      <button className="text-zinc-500 hover:text-zinc-200 disabled:opacity-20" disabled={i === order.length - 1} onClick={() => moveProvider(i, 1)} aria-label="Move down"><ArrowDown className="h-3.5 w-3.5" /></button>
                    </div>
                    <div>
                      <div className="flex items-center gap-2 text-sm font-medium text-white">
                        {i + 1}. {info.label}
                        {needsKey && (v<boolean>(`${keyName}_set`) ? <Badge tone="success">key saved</Badge> : <Badge tone="warning">no key</Badge>)}
                      </div>
                      <p className="mt-0.5 max-w-xl text-xs text-zinc-400">{info.note}</p>
                    </div>
                  </div>
                  <Toggle checked={!!v<boolean>(enabledKey)} onChange={(x) => set(enabledKey, x)} label="Enabled" />
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-3">
                  {needsKey && (
                    <div className="min-w-[260px] flex-1">
                      <SecretInput value={secrets[keyName] ?? ""} isSet={!!v<boolean>(`${keyName}_set`)} placeholder="Paste your API key"
                        onChange={(x) => setSecrets((s) => ({ ...s, [keyName]: x }))} />
                    </div>
                  )}
                  {needsKey && v<boolean>(`${keyName}_set`) && (
                    <Button size="sm" variant="ghost" onClick={() => clearSecret(keyName)} icon={<Trash2 className="h-3.5 w-3.5" />}>Remove key</Button>
                  )}
                  {info.signup && (
                    <a href={info.signup} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-300 hover:text-brand-200">
                      Get a free key <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                  <TestButton provider={name} label={secrets[keyName] ? "Save first, then test" : "Test"} />
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      <Card title="Script writer (LLM)" subtitle="Runs locally with Ollama. An OpenAI-compatible endpoint (e.g. LM Studio, llama.cpp server, or a paid API you choose) can be used instead.">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Provider">
            <Select value={v<string>("llm_provider")} onChange={(e) => set("llm_provider", e.target.value)}>
              <option value="ollama">Ollama (local)</option>
              <option value="openai_compatible">OpenAI-compatible endpoint</option>
              <option value="mock">Offline template (testing only)</option>
            </Select>
          </Field>
          <div />
          {v<string>("llm_provider") !== "openai_compatible" ? (
            <>
              <Field label="Ollama URL"><Input value={v<string>("ollama_url")} onChange={(e) => set("ollama_url", e.target.value)} /></Field>
              <Field label="Model" hint="qwen2.5:3b is fast on CPU. Install others with `ollama pull <model>`.">
                <Input value={v<string>("ollama_model")} onChange={(e) => set("ollama_model", e.target.value)} />
              </Field>
              <div className="md:col-span-2"><TestButton provider="ollama" label="Test Ollama" /></div>
            </>
          ) : (
            <>
              <Field label="Base URL" hint="e.g. http://127.0.0.1:1234/v1"><Input value={v<string>("openai_compatible_base_url")} onChange={(e) => set("openai_compatible_base_url", e.target.value)} /></Field>
              <Field label="Model"><Input value={v<string>("openai_compatible_model")} onChange={(e) => set("openai_compatible_model", e.target.value)} /></Field>
              <Field label="API key" hint="Leave empty for local servers.">
                <SecretInput value={secrets.openai_compatible_api_key ?? ""} isSet={!!v<boolean>("openai_compatible_api_key_set")}
                  onChange={(x) => setSecrets((s) => ({ ...s, openai_compatible_api_key: x }))} />
              </Field>
              <div className="flex items-end"><TestButton provider="openai_compatible" label="Test endpoint" /></div>
            </>
          )}
        </div>
      </Card>

      <Card title="Animated mode" subtitle="Characters and places are drawn once per video by a local image model, then animated with camera moves, parallax and effects.">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Image model">
            <Select value={v<string>("image_provider")} onChange={(e) => set("image_provider", e.target.value)}>
              <option value="sdxl_lightning">SDXL-Lightning (local, 4 steps)</option>
              <option value="none">Off (animated videos use stock pictures)</option>
              <option value="mock">Test pictures (testing only)</option>
            </Select>
          </Field>
          <Field label="Runs on" hint="Auto uses the Apple GPU (MPS) when available. CPU takes minutes per picture.">
            <Select value={v<string>("image_device")} disabled={v<string>("image_provider") !== "sdxl_lightning"} onChange={(e) => set("image_device", e.target.value)}>
              <option value="auto">Auto</option>
              <option value="mps">Apple GPU (MPS)</option>
              <option value="cpu">CPU</option>
            </Select>
          </Field>
          {health && (
            <div className="space-y-1.5 md:col-span-2">
              {([["Image model", health.animation.image], ["Depth (parallax)", health.animation.depth], ["Cut-outs", health.animation.cutout]] as const).map(([label, h]) => (
                <div key={label} className="flex items-start gap-2 text-xs">
                  {h.ok ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" /> : <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />}
                  <span className="text-zinc-400">{label}:</span>
                  <span className="min-w-0 text-zinc-200">{h.message}</span>
                </div>
              ))}
              {!health.animation.image.ok && v<string>("image_provider") === "sdxl_lightning" && (
                <p className="pt-1 text-xs text-zinc-500">Install with <code className="rounded bg-zinc-800 px-1">./scripts/setup.sh --animation</code> (about 7 GB, one time).</p>
              )}
            </div>
          )}
        </div>
      </Card>

      <Card title="Voices" subtitle="Piper neural voices run offline on the CPU. macOS system voices are also available as a fallback.">
        <div className="mb-5 grid gap-4 md:grid-cols-2">
          <Field label="Default voice for new videos">
            <Select value={v<string>("default_voice")} onChange={(e) => set("default_voice", e.target.value)}>
              {piperVoices.map((x) => <option key={x.id} value={x.id}>{x.name} — {x.language_name}</option>)}
              {!installedIds.has(v<string>("default_voice")) && <option value={v<string>("default_voice")}>{v<string>("default_voice")} (not installed)</option>}
            </Select>
          </Field>
          <div className="flex items-end"><TestButton provider="piper" label="Test voice engine" /></div>
        </div>
        <VoiceCatalog installed={installedIds} onInstalled={() => voices.refresh()} />
      </Card>

      <Card title="Pronunciation" subtitle="Words replaced before speaking (captions keep the original text).">
        <div className="space-y-2">
          {pron.map(([k, val], i) => (
            <div key={i} className="flex gap-2">
              <Input value={k} placeholder="Written" onChange={(e) => setPron(pron.map((p, j) => (j === i ? [e.target.value, p[1]] : p)))} className="w-48" />
              <Input value={val} placeholder="Spoken as" onChange={(e) => setPron(pron.map((p, j) => (j === i ? [p[0], e.target.value] : p)))} className="flex-1" />
              <Button variant="ghost" size="sm" onClick={() => setPron(pron.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 className="h-4 w-4" /></Button>
            </div>
          ))}
          <Button variant="ghost" size="sm" onClick={() => setPron([...pron, ["", ""]])} icon={<Plus className="h-3.5 w-3.5" />}>Add word</Button>
        </div>
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Subtitles">
          <div className="space-y-4">
            <Field label="Timing engine" hint="Script timing is instant and exact text. Whisper aligns words to the audio (optional install: pip install -r backend/requirements-optional.txt).">
              <Select value={v<string>("subtitle_provider")} onChange={(e) => set("subtitle_provider", e.target.value)}>
                <option value="script">Script-based (default)</option>
                <option value="faster_whisper">faster-whisper word alignment (INT8, CPU)</option>
              </Select>
            </Field>
            {v<string>("subtitle_provider") === "faster_whisper" && (
              <>
                <Field label="Whisper model">
                  <Select value={v<string>("whisper_model")} onChange={(e) => set("whisper_model", e.target.value)}>
                    {["tiny", "base", "small"].map((m) => <option key={m} value={m}>{m}</option>)}
                  </Select>
                </Field>
                <TestButton provider="faster_whisper" />
              </>
            )}
          </div>
        </Card>

        <Card title="Rendering" subtitle="Defaults for new renders; projects can override resolution and frame rate.">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Resolution (short side)">
              <Select value={v<number>("render_resolution")} onChange={(e) => set("render_resolution", Number(e.target.value))}>
                {[480, 720, 1080].map((r) => <option key={r} value={r}>{r}p</option>)}
              </Select>
            </Field>
            <Field label="Frame rate">
              <Select value={v<number>("render_fps")} onChange={(e) => set("render_fps", Number(e.target.value))}>
                {[24, 25, 30].map((r) => <option key={r} value={r}>{r} fps</option>)}
              </Select>
            </Field>
            <Field label="Encoder" hint="VideoToolbox uses the Mac's media engine: faster, slightly larger files.">
              <Select value={v<string>("video_encoder")} onChange={(e) => set("video_encoder", e.target.value)}>
                <option value="libx264">libx264 (CPU, best quality per MB)</option>
                <option value="h264_videotoolbox">h264_videotoolbox (hardware)</option>
              </Select>
            </Field>
            <Field label="x264 preset">
              <Select value={v<string>("x264_preset")} disabled={v<string>("video_encoder") !== "libx264"} onChange={(e) => set("x264_preset", e.target.value)}>
                {["ultrafast", "superfast", "veryfast", "faster", "fast", "medium"].map((p) => <option key={p} value={p}>{p}</option>)}
              </Select>
            </Field>
            <Field label={`Quality (CRF ${v<number>("x264_crf")})`} hint="Lower = better quality, bigger file. 18–24 is typical.">
              <input type="range" min={16} max={30} value={v<number>("x264_crf")} disabled={v<string>("video_encoder") !== "libx264"}
                onChange={(e) => set("x264_crf", Number(e.target.value))} className="w-full" />
            </Field>
            <div className="flex items-end"><TestButton provider="ffmpeg" label="Test FFmpeg" /></div>
          </div>
        </Card>
      </div>

      <Card title="System">
        <dl className="grid gap-x-6 gap-y-2 text-xs sm:grid-cols-2">
          {Object.entries({ ...paths, ...env }).map(([k, val]) => (
            <div key={k} className="flex justify-between gap-4 border-b border-zinc-800/60 pb-1.5">
              <dt className="capitalize text-zinc-500">{k.replace(/_/g, " ")}</dt>
              <dd className="truncate text-right font-mono text-zinc-300" title={String(val)}>{String(val)}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-zinc-500">Worker concurrency and FFmpeg threads are set in the .env file (WORKER_CONCURRENCY, FFMPEG_THREADS); restart with ./stop.sh && ./start.sh.</p>
      </Card>

      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-zinc-800 bg-zinc-950/90 backdrop-blur md:left-60">
        <div className="mx-auto flex max-w-7xl items-center justify-end gap-3 px-4 py-3 sm:px-6 lg:px-8">
          {dirty && <span className="text-xs text-amber-300">{Object.keys(changed).length} unsaved change{Object.keys(changed).length > 1 ? "s" : ""}</span>}
          <Button onClick={save} disabled={!dirty} loading={saving} icon={<Save className="h-4 w-4" />}>Save settings</Button>
        </div>
      </div>
    </div>
  );
}

export default function SettingsPage() {
  const settings = useAsync(() => api.getSettings(), []);
  const [version, setVersion] = useState(0);
  return (
    <div>
      <PageHeader title="Settings" subtitle="Stored in the local database; values from .env are the defaults." />
      {settings.error && <Alert tone="danger">{settings.error}</Alert>}
      {!settings.data && !settings.error && <PageLoader />}
      {settings.data && (
        <SettingsForm key={version} initial={settings.data.values} paths={settings.data.paths} env={settings.data.env}
          reload={async () => { await settings.refresh(); setVersion((x) => x + 1); }} />
      )}
    </div>
  );
}
