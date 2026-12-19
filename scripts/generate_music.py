#!/usr/bin/env python3
"""Synthesise the bundled background-music library (original, royalty-free, CC0).

No music is downloaded: every track is generated here from oscillators, envelopes, filtered
noise and a convolution reverb, then encoded to AAC with FFmpeg.

Usage: python scripts/generate_music.py [--force]
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "storage" / "music"
SR = 44100
RNG = np.random.default_rng(7)


def midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def osc(kind: str, freq: float, dur: float, detune: float = 0.0) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    ph = 2 * np.pi * freq * (1 + detune) * t
    if kind == "sine":
        return np.sin(ph)
    if kind == "tri":
        return 2 / np.pi * np.arcsin(np.sin(ph))
    if kind == "saw":
        return 2 * ((freq * (1 + detune) * t) % 1.0) - 1
    raise ValueError(kind)


def env(n: int, attack: float, release: float, sustain: float = 1.0) -> np.ndarray:
    e = np.full(n, sustain, dtype=np.float64)
    a, r = min(int(attack * SR), n), min(int(release * SR), n)
    if a:
        e[:a] = np.linspace(0, sustain, a)
    if r:
        e[n - r:] *= np.linspace(1, 0, r)
    return e


def pluck(freq: float, dur: float, decay: float = 3.0, kind: str = "tri") -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = osc(kind, freq, dur) * 0.7 + osc("sine", freq * 2, dur) * 0.2
    e = np.exp(-decay * t)
    e[: int(0.004 * SR)] = np.linspace(0, 1, int(0.004 * SR))
    return tone * e


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    spec = np.fft.rfft(x, axis=0)
    freqs = np.fft.rfftfreq(x.shape[0], 1 / SR)
    resp = 1 / np.sqrt(1 + (freqs / cutoff) ** 4)
    return np.fft.irfft(spec * (resp[:, None] if x.ndim > 1 else resp), n=x.shape[0], axis=0)


def highpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    return x - lowpass(x, cutoff)


def reverb(x: np.ndarray, seconds: float = 2.5, wet: float = 0.3) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    out = np.zeros_like(x)
    for ch in range(x.shape[1]):
        ir = RNG.standard_normal(n) * np.exp(-3.0 * t / seconds)
        ir = lowpass(ir, 6000)
        ir /= np.sqrt(np.sum(ir ** 2))
        size = x.shape[0] + n
        y = np.fft.irfft(np.fft.rfft(x[:, ch], size) * np.fft.rfft(ir, size), size)[: x.shape[0]]
        # wrap the tail to the start so the track loops without a gap in the reverb
        tail = np.fft.irfft(np.fft.rfft(x[:, ch], size) * np.fft.rfft(ir, size), size)[x.shape[0]:]
        y[: tail.size] += tail[: x.shape[0]]
        out[:, ch] = y
    return x * (1 - wet) + out * wet * 0.6


def place(buf: np.ndarray, sig: np.ndarray, start: float, gain: float = 1.0, pan: float = 0.0) -> None:
    s0 = int(start * SR) % buf.shape[0]
    n = min(sig.size, buf.shape[0] - s0)
    left, right = gain * (1 - max(pan, 0)), gain * (1 + min(pan, 0))
    buf[s0:s0 + n, 0] += sig[:n] * left
    buf[s0:s0 + n, 1] += sig[:n] * right
    if n < sig.size:  # wrap around for seamless looping
        rest = sig[n:]
        buf[: rest.size, 0] += rest * left
        buf[: rest.size, 1] += rest * right


def pad_chord(buf, notes, start, dur, gain=0.12, cutoff=1800):
    for i, nt in enumerate(notes):
        f = midi(nt)
        n = int(dur * SR)
        tone = (osc("saw", f, dur, 0.003) + osc("saw", f, dur, -0.004) + 0.6 * osc("tri", f, dur)) / 2.6
        tone = lowpass(tone, cutoff)
        tone *= env(n, dur * 0.3, dur * 0.35)
        place(buf, tone, start, gain, pan=(i - len(notes) / 2) * 0.15)


def kick(dur=0.4):
    t = np.arange(int(dur * SR)) / SR
    f = 120 * np.exp(-18 * t) + 45
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-7 * t)


def hat(dur=0.08):
    n = int(dur * SR)
    return highpass(RNG.standard_normal(n), 7000) * np.exp(-50 * np.arange(n) / SR)


def finish(buf: np.ndarray, rev: float = 0.3) -> np.ndarray:
    out = reverb(buf, wet=rev)
    out = highpass(out, 35)
    out /= max(np.abs(out).max(), 1e-6)
    return out * 0.85


def calm(bars=16, bpm=70):
    beat = 60 / bpm
    bar = 4 * beat
    buf = np.zeros((int(bars * bar * SR), 2))
    prog = [[60, 64, 67, 71], [57, 60, 64, 67], [53, 57, 60, 64], [55, 59, 62, 67]]
    for b in range(bars):
        pad_chord(buf, prog[b % 4], b * bar, bar * 1.05, gain=0.11, cutoff=1400)
        pent = [72, 74, 76, 79, 81]
        for k in range(4):
            if RNG.random() < 0.6:
                place(buf, pluck(midi(pent[RNG.integers(0, 5)]), 2.5, 2.2, "sine"), b * bar + k * beat,
                      0.08, pan=RNG.uniform(-0.5, 0.5))
    return finish(buf, 0.45)


def upbeat(bars=24, bpm=112):
    beat = 60 / bpm
    bar = 4 * beat
    buf = np.zeros((int(bars * bar * SR), 2))
    prog = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]
    roots = [45, 41, 48, 43]
    for b in range(bars):
        chord = prog[b % 4]
        pad_chord(buf, chord, b * bar, bar, gain=0.06, cutoff=2500)
        for k in range(8):
            nt = chord[k % 3] + 12 * (k // 3 % 2)
            place(buf, pluck(midi(nt), beat, 6.0, "saw") * 0.5, b * bar + k * beat / 2, 0.07,
                  pan=0.3 if k % 2 else -0.3)
        for k in range(4):
            place(buf, kick(), b * bar + k * beat, 0.32)
            place(buf, hat(), b * bar + k * beat + beat / 2, 0.05, pan=0.2)
            place(buf, lowpass(osc("saw", midi(roots[b % 4]), beat * 0.9), 400) * env(int(beat * 0.9 * SR), 0.01, 0.1),
                  b * bar + k * beat, 0.16)
    return finish(buf, 0.2)


def cinematic(bars=12, bpm=60):
    beat = 60 / bpm
    bar = 4 * beat
    buf = np.zeros((int(bars * bar * SR), 2))
    prog = [[45, 57, 60, 64], [41, 53, 57, 60], [48, 55, 60, 64], [43, 55, 59, 62]]
    for b in range(bars):
        pad_chord(buf, prog[b % 4], b * bar, bar * 1.1, gain=0.12, cutoff=1100 + 600 * (b % 4) / 3)
        if b % 2 == 0:
            place(buf, kick(1.2) * 0.8, b * bar, 0.4)
        for k in range(4):
            place(buf, pluck(midi(prog[b % 4][1 + k % 3] + 12), beat * 2, 1.5, "sine"), b * bar + k * beat, 0.05)
    return finish(buf, 0.5)


def ambient(bars=12, bpm=64):
    beat = 60 / bpm
    bar = 4 * beat
    total = bars * bar
    buf = np.zeros((int(total * SR), 2))
    wind = lowpass(RNG.standard_normal((buf.shape[0], 2)), 500)
    wind *= (0.6 + 0.4 * np.sin(2 * np.pi * np.arange(buf.shape[0]) / SR / (total / 2)))[:, None]
    buf += wind * 0.15
    prog = [[50, 57, 62, 66], [47, 54, 59, 62], [43, 50, 55, 59], [45, 52, 57, 61]]
    for b in range(bars):
        pad_chord(buf, prog[b % 4], b * bar, bar * 1.1, gain=0.09, cutoff=900)
        for k in range(2):
            place(buf, pluck(midi(prog[b % 4][2 + k] + 12), 3.0, 1.2, "sine"), b * bar + k * 2 * beat + beat * 0.5,
                  0.06, pan=-0.4 + 0.8 * k)
    return finish(buf, 0.5)


def dark(bars=12, bpm=72):
    beat = 60 / bpm
    bar = 4 * beat
    buf = np.zeros((int(bars * bar * SR), 2))
    drone = lowpass(osc("saw", midi(38), bars * bar) + osc("saw", midi(38), bars * bar, 0.006), 300)
    place(buf, drone * 0.5, 0, 0.18)
    prog = [[50, 53, 57], [46, 50, 53], [48, 51, 55], [49, 52, 56]]
    for b in range(bars):
        pad_chord(buf, prog[b % 4], b * bar, bar * 1.05, gain=0.09, cutoff=800)
        for k in range(4):
            place(buf, kick(0.6) * 0.7, b * bar + k * beat, 0.22 if k in (0, 2) else 0.1)
    return finish(buf, 0.4)


TRACKS = [
    ("calm_ambient", "Calm Ambient", "calm", calm),
    ("uplifting_pulse", "Uplifting Pulse", "upbeat", upbeat),
    ("cinematic_rise", "Cinematic Rise", "cinematic", cinematic),
    ("deep_ambient", "Deep Ambient", "ambient", ambient),
    ("dark_tension", "Dark Tension", "dark", dark),
]


def write_track(name: str, title: str, mood: str, audio: np.ndarray) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    wav = OUT / f"{name}.tmp.wav"
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    m4a = OUT / f"{name}.m4a"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a", "160k", str(m4a)], check=True)
    wav.unlink()
    (OUT / f"{name}.json").write_text(json.dumps({
        "title": title, "mood": mood, "author": "AI Video Generator (procedurally generated)",
        "license": "CC0 — original audio synthesised locally by scripts/generate_music.py"}, indent=2))
    print(f"  {m4a.name}: {audio.shape[0] / SR:.0f}s")


def main() -> int:
    force = "--force" in sys.argv
    print("Generating background music library...")
    for name, title, mood, fn in TRACKS:
        if (OUT / f"{name}.m4a").exists() and not force:
            print(f"  {name}.m4a: exists")
            continue
        write_track(name, title, mood, fn())
    return 0


if __name__ == "__main__":
    sys.exit(main())
