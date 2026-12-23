"use client";

import clsx from "clsx";
import { Field, Segmented, Select } from "@/components/ui";
import { assetUrl } from "@/lib/api";
import type { AnimationOptions, ArtAsset, Direction } from "@/lib/types";

/** Same limits as backend/services/animation/presets.py */
export const MAX_ON_SCREEN = 3;
export const MAX_EFFECTS = 3;

/** Where the compositor stands characters (backend/services/animation/spec.py SLOTS, CHAR_HEIGHT). */
const SLOTS: Record<number, number[]> = { 1: [0.4], 2: [0.31, 0.69], 3: [0.24, 0.5, 0.76] };
const CHAR_HEIGHT: Record<number, number> = { 1: 0.44, 2: 0.42, 3: 0.38 };

export function cleanDirection(d: Direction | null): Direction | null {
  if (!d) return null;
  return {
    characters: d.characters.map((c) => ({ id: c.id, action: c.action })),
    place: d.place, time: d.time, mood: d.mood, effects: [...d.effects], camera: d.camera, shot: d.shot,
  };
}

export function blankDirection(art: ArtAsset[]): Direction {
  return {
    characters: [], place: art.find((a) => a.kind === "place")?.key ?? "", time: "day", mood: "calm",
    effects: [], camera: "push_in", shot: "wide",
  };
}

/** The characters standing in the scene preview, roughly where the video puts them (first frame, wide shot). */
export function CharacterOverlay({ direction, art }: { direction: Direction | null; art: ArtAsset[] }) {
  if (!direction?.characters.length) return null;
  const n = Math.min(direction.characters.length, MAX_ON_SCREEN);
  return (
    <>
      {direction.characters.slice(0, n).map((c, i) => {
        const a = art.find((x) => x.kind === "character" && x.key === c.id);
        const src = a?.cutout_url ?? null;
        if (!src) return null;
        return (
          // eslint-disable-next-line @next/next/no-img-element
          <img key={c.id} src={assetUrl(src)} alt={a?.name ?? ""} title={a?.name}
            className="pointer-events-none absolute -translate-x-1/2 object-contain drop-shadow-[0_4px_6px_rgba(0,0,0,0.5)]"
            style={{ left: `${SLOTS[n][i] * 100}%`, bottom: "10%", height: `${CHAR_HEIGHT[n] * 100}%` }} />
        );
      })}
    </>
  );
}

export function DirectionEditor({ value, onChange, art, options, disabled }: {
  value: Direction;
  onChange: (d: Direction) => void;
  art: ArtAsset[];
  options: AnimationOptions;
  disabled?: boolean;
}) {
  const characters = art.filter((a) => a.kind === "character");
  const places = art.filter((a) => a.kind === "place");
  const set = <K extends keyof Direction>(k: K, v: Direction[K]) => onChange({ ...value, [k]: v });
  const onScreen = (id: string) => value.characters.find((c) => c.id === id);
  const full = value.characters.length >= MAX_ON_SCREEN;

  function toggleCharacter(id: string) {
    if (onScreen(id)) set("characters", value.characters.filter((c) => c.id !== id));
    else if (!full) set("characters", [...value.characters, { id, action: value.characters.length ? "enter_right" : "idle" }]);
  }

  function toggleEffect(id: string) {
    if (value.effects.includes(id)) set("effects", value.effects.filter((e) => e !== id));
    else if (value.effects.length < MAX_EFFECTS) set("effects", [...value.effects, id]);
  }

  return (
    <div className="space-y-5">
      <Field label={`Characters on screen · ${value.characters.length}/${MAX_ON_SCREEN}`}
        hint="Left to right in the order you pick them. Each one does one action in this scene.">
        {characters.length === 0 ? (
          <p className="text-xs text-zinc-500">No characters in this video. Add one on the Characters & Places page.</p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {characters.map((a) => {
              const c = onScreen(a.key);
              const order = value.characters.findIndex((x) => x.id === a.key);
              return (
                <div key={a.key} className={clsx("rounded-lg border p-2 transition-colors",
                  c ? "border-brand-500 bg-brand-500/10" : "border-zinc-800 bg-zinc-950/60")}>
                  <button type="button" disabled={disabled || (!c && full)} onClick={() => toggleCharacter(a.key)}
                    className="flex w-full items-center gap-2 text-left disabled:cursor-not-allowed disabled:opacity-50">
                    <div className="flex h-12 w-10 shrink-0 items-end justify-center overflow-hidden rounded bg-zinc-900">
                      {a.cutout_url || a.image_url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={assetUrl(a.cutout_url ?? a.image_url)} alt="" className="h-full w-full object-contain" />
                      ) : null}
                    </div>
                    <span className="min-w-0 flex-1 truncate text-sm text-zinc-100">{a.name}</span>
                    {c && <span className="flex h-5 w-5 items-center justify-center rounded-full bg-brand-600 text-[10px] font-semibold text-white">{order + 1}</span>}
                  </button>
                  {c && (
                    <Select aria-label={`${a.name}'s action`} value={c.action} disabled={disabled} className="mt-2"
                      onChange={(e) => set("characters", value.characters.map((x) => x.id === a.key ? { ...x, action: e.target.value } : x))}>
                      {options.actions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                    </Select>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Field>

      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Place" hint={places.length ? undefined : "No places yet. Add one on the Characters & Places page."}>
          <Select value={value.place} disabled={disabled || !places.length} onChange={(e) => set("place", e.target.value)}>
            {!value.place && <option value="">Choose a place…</option>}
            {places.map((p) => <option key={p.key} value={p.key}>{p.name}{p.status !== "ready" ? " (not drawn yet)" : ""}</option>)}
          </Select>
        </Field>
        <Field label="Mood" hint="Sets the colour grade.">
          <Select value={value.mood} disabled={disabled} onChange={(e) => set("mood", e.target.value)}>
            {options.moods.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </Select>
        </Field>
        <Field label="Time of day">
          <Segmented value={value.time} onChange={(v) => !disabled && set("time", v)}
            options={options.times.map((o) => ({ value: o.id, label: o.label }))} />
        </Field>
        <Field label="Shot">
          <Segmented value={value.shot} onChange={(v) => !disabled && set("shot", v)}
            options={options.shots.map((o) => ({ value: o.id, label: o.label }))} />
        </Field>
        <Field label="Camera" className="md:col-span-2" hint="Longer scenes cut to a second camera move at a sentence break.">
          <Select value={value.camera} disabled={disabled} onChange={(e) => set("camera", e.target.value)}>
            {options.cameras.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </Select>
        </Field>
      </div>

      <Field label={`Effects · ${value.effects.length}/${MAX_EFFECTS}`}>
        <div className="flex flex-wrap gap-1.5">
          {options.effects.map((o) => {
            const on = value.effects.includes(o.id);
            return (
              <button key={o.id} type="button" disabled={disabled || (!on && value.effects.length >= MAX_EFFECTS)}
                onClick={() => toggleEffect(o.id)}
                className={clsx("rounded-full border px-2.5 py-1 text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-40",
                  on ? "border-brand-500 bg-brand-500/15 text-brand-200" : "border-zinc-700 text-zinc-300 hover:border-zinc-500")}>
                {o.label}
              </button>
            );
          })}
        </div>
      </Field>
    </div>
  );
}
