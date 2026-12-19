"""Narration synthesis per scene.

Each sentence is synthesised separately and joined with short pauses. This keeps long narration
stable in Piper and gives exact phrase timings that drive the subtitles.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from backend.providers.tts.base import TTSProvider, write_wav
from backend.utils.errors import ProviderError
from backend.utils.text import split_sentences, stable_hash

SENTENCE_PAUSE = 0.24
CLAUSE_PAUSE = 0.12
CALIBRATION_TEXT = ("Every great story starts with a simple question. Here is what happens next, and why it "
                    "matters more than most people think. Scientists have studied this for many years, and the "
                    "results are surprising. Let us take a closer look at how it really works.")


@dataclass
class SynthesisResult:
    path: Path
    duration: float
    sample_rate: int
    segments: list[dict]
    text_hash: str


def apply_pronunciations(text: str, lexicon: dict[str, str]) -> str:
    out = text
    for src, dst in sorted(lexicon.items(), key=lambda kv: -len(kv[0])):
        if not src:
            continue
        if re.match(r"^\w", src) and re.search(r"\w$", src):
            out = re.sub(rf"\b{re.escape(src)}\b", dst, out)
        else:
            out = out.replace(src, f" {dst} ")
    return re.sub(r"\s+", " ", out).strip()


def trim_silence(samples: np.ndarray, sr: int, threshold: float = 0.012, keep: float = 0.04) -> np.ndarray:
    if samples.size == 0:
        return samples
    idx = np.where(np.abs(samples) > threshold)[0]
    if idx.size == 0:
        return samples
    pad = int(keep * sr)
    return samples[max(idx[0] - pad, 0): min(idx[-1] + pad, samples.size)]


def narration_hash(narration: str, voice_id: str, rate: float, provider: str, lexicon: dict[str, str],
                   tempo: float = 1.0) -> str:
    return stable_hash({"t": narration.strip(), "v": voice_id, "r": round(rate, 3), "p": provider, "l": lexicon,
                        "tempo": round(tempo, 3), "ver": 3})


def time_stretch(samples: np.ndarray, sr: int, tempo: float) -> np.ndarray:
    """Pitch-preserving speed change with FFmpeg's atempo filter (tempo > 1 = faster)."""
    import subprocess

    from backend.config import get_settings

    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    proc = subprocess.run(
        [get_settings().ffmpeg, "-v", "error", "-f", "s16le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
         "-filter:a", f"atempo={tempo:.4f}", "-f", "s16le", "-ar", str(sr), "-ac", "1", "pipe:1"],
        input=pcm, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise ProviderError("Could not adjust narration tempo", detail=proc.stderr.decode(errors="replace")[-300:])
    return np.frombuffer(proc.stdout, dtype="<i2").astype(np.float32) / 32768.0


class VoiceService:
    def __init__(self, tts: TTSProvider, lexicon: dict[str, str] | None = None):
        self.tts = tts
        self.lexicon = lexicon or {}

    def synthesize(self, narration: str, voice_id: str, rate: float, out_dir: Path, name: str,
                   tempo: float = 1.0) -> SynthesisResult:
        sentences = split_sentences(narration)
        if not sentences:
            raise ProviderError("Scene narration is empty")
        chunks: list[np.ndarray] = []
        segments: list[dict] = []
        sr = 22050
        t = 0.0
        for i, sentence in enumerate(sentences):
            spoken = apply_pronunciations(sentence, self.lexicon)
            audio, sr = self.tts.synthesize(spoken, voice_id, rate)
            audio = trim_silence(np.asarray(audio, dtype=np.float32), sr)
            if audio.size == 0:
                continue
            dur = audio.size / sr
            segments.append({"text": sentence, "start": round(t, 3), "end": round(t + dur, 3)})
            chunks.append(audio)
            t += dur
            if i < len(sentences) - 1:
                pause = SENTENCE_PAUSE if sentence.rstrip()[-1:] in ".!?।" else CLAUSE_PAUSE
                chunks.append(np.zeros(int(pause * sr), dtype=np.float32))
                t += pause
        if not chunks:
            raise ProviderError("Voice synthesis produced no audio")
        samples = np.concatenate(chunks)
        if abs(tempo - 1.0) > 0.005:
            samples = time_stretch(samples, sr, tempo)
            segments = [{**seg, "start": round(seg["start"] / tempo, 3), "end": round(seg["end"] / tempo, 3)}
                        for seg in segments]
        out_dir.mkdir(parents=True, exist_ok=True)
        h = narration_hash(narration, voice_id, rate, self.tts.name, self.lexicon, tempo)
        path = out_dir / f"{name}_{h[:10]}.wav"
        write_wav(path, samples, sr)
        return SynthesisResult(path, samples.size / sr, sr, segments, h)

    def preview(self, text: str, voice_id: str, rate: float, out_dir: Path) -> Path:
        text = text.strip()[:400] or CALIBRATION_TEXT
        name = f"preview_{stable_hash([text, voice_id, rate])[:12]}"
        existing = list(out_dir.glob(f"{name}_*.wav"))
        if existing:
            return existing[0]
        return self.synthesize(text, voice_id, rate, out_dir, name).path

    def measure_words_per_second(self, voice_id: str, rate: float) -> float:
        """Speaking speed measured exactly like scene narration (per-sentence synthesis + pauses)."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            result = self.synthesize(CALIBRATION_TEXT, voice_id, rate, Path(tmp), "calibration")
        return round(len(CALIBRATION_TEXT.split()) / max(result.duration, 0.5), 3)
