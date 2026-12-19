"""Background music library and narration-aware mixing (ducking + fades).

Only local files are used. The bundled tracks are synthesised by scripts/generate_music.py
(original, royalty-free). Users may add their own licensed tracks to storage/music with an
optional sidecar JSON: {"title": ..., "mood": ..., "license": ..., "author": ...}.
"""
from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import Any

import numpy as np

from backend.utils.ffmpeg import decode_audio, probe

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
STYLE_MOODS = {"cinematic": ["cinematic", "ambient"], "vibrant": ["upbeat"], "minimal": ["calm", "ambient"],
               "documentary": ["ambient", "calm"], "dark": ["dark", "cinematic"]}
SAMPLE_RATE = 44100


class MusicLibrary:
    def __init__(self, music_dir: Path):
        self.dir = music_dir

    def list_tracks(self) -> list[dict[str, Any]]:
        tracks = []
        for f in sorted(self.dir.glob("*")):
            if f.suffix.lower() not in AUDIO_EXT:
                continue
            meta: dict[str, Any] = {}
            side = f.with_suffix(".json")
            if side.exists():
                try:
                    meta = json.loads(side.read_text())
                except ValueError:
                    meta = {}
            try:
                duration = probe(f).duration
            except Exception:  # noqa: BLE001 — unreadable file: skip it
                continue
            tracks.append({"id": f.name, "title": meta.get("title") or f.stem.replace("_", " ").title(),
                           "mood": meta.get("mood", ""), "license": meta.get("license", "User provided"),
                           "author": meta.get("author", ""), "duration": round(duration, 1), "path": str(f)})
        return tracks

    def resolve(self, track: str | None, style: str) -> Path | None:
        """'none'/None -> no music; 'auto' -> pick by style mood; otherwise a file name in the library."""
        if not track or track == "none":
            return None
        if track != "auto":
            p = self.dir / Path(track).name
            return p if p.exists() else None
        tracks = self.list_tracks()
        for mood in STYLE_MOODS.get(style, []):
            for t in tracks:
                if t["mood"] == mood:
                    return Path(t["path"])
        return Path(tracks[0]["path"]) if tracks else None


def _ramp_envelope(length: int, intervals: list[tuple[int, int]], duck: float, attack: int, release: int) -> np.ndarray:
    env = np.ones(length, dtype=np.float32)
    for start, end in intervals:
        a0 = max(start - attack, 0)
        r1 = min(end + release, length)
        env[start:end] = np.minimum(env[start:end], duck)
        if start > a0:
            env[a0:start] = np.minimum(env[a0:start], np.linspace(1.0, duck, start - a0, dtype=np.float32))
        if r1 > end:
            env[end:r1] = np.minimum(env[end:r1], np.linspace(duck, 1.0, r1 - end, dtype=np.float32))
    return env


def mix_audio(total_seconds: float, narration: list[tuple[Path, float]], music: Path | None, music_volume: float,
              out_path: Path, duck_level: float = 0.3, fade_in: float = 1.5, fade_out: float = 3.0) -> dict[str, Any]:
    """Place narration clips on the timeline, loop/duck/fade music under them, write 16-bit stereo WAV."""
    n = int(round(total_seconds * SAMPLE_RATE))
    voice = np.zeros(n, dtype=np.float32)
    intervals: list[tuple[int, int]] = []
    for path, start in narration:
        samples = decode_audio(path, SAMPLE_RATE, 1)
        s0 = int(round(start * SAMPLE_RATE))
        s1 = min(s0 + samples.size, n)
        if s0 >= n or s1 <= s0:
            continue
        voice[s0:s1] += samples[: s1 - s0]
        intervals.append((s0, s1))
    mix = np.stack([voice, voice], axis=1) * 0.95
    music_peak = 0.0
    if music is not None and music_volume > 0:
        track = decode_audio(music, SAMPLE_RATE, 2)
        if track.size:
            xf = min(int(0.5 * SAMPLE_RATE), track.shape[0] // 4)
            reps = int(np.ceil(n / max(track.shape[0] - xf, 1)))
            if reps > 1:  # crossfade loop seams by 0.5s
                pieces = [track]
                for _ in range(reps - 1):
                    prev, nxt = pieces[-1], track.copy()
                    ramp = np.linspace(0, 1, xf, dtype=np.float32)[:, None]
                    nxt[:xf] = prev[-xf:] * (1 - ramp) + nxt[:xf] * ramp
                    pieces[-1] = prev[:-xf]
                    pieces.append(nxt)
                track = np.concatenate(pieces)
            track = track[:n]
            if track.shape[0] < n:
                track = np.pad(track, ((0, n - track.shape[0]), (0, 0)))
            env = _ramp_envelope(n, intervals, duck_level, int(0.25 * SAMPLE_RATE), int(0.6 * SAMPLE_RATE))
            fi, fo = min(int(fade_in * SAMPLE_RATE), n), min(int(fade_out * SAMPLE_RATE), n)
            if fi:
                env[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)
            if fo:
                env[n - fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
            # normalise the music bed so 'music_volume' behaves the same for every track
            rms = float(np.sqrt(np.mean(track ** 2))) or 1.0
            track = track * (0.25 / rms) * float(music_volume) * env[:, None]
            music_peak = float(np.abs(track).max())
            mix = mix + track
    peak = float(np.abs(mix).max()) if mix.size else 0.0
    if peak > 0.98:
        mix *= 0.98 / peak
    pcm = (np.clip(mix, -1, 1) * 32767).astype("<i2")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return {"narration_intervals": [(a / SAMPLE_RATE, b / SAMPLE_RATE) for a, b in intervals],
            "peak": round(peak, 3), "music_peak": round(music_peak, 3)}
