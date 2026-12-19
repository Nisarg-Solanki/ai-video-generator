"""Voice generation, subtitle timing/SRT and music mixing."""
from __future__ import annotations

import wave

import numpy as np
import pytest

from backend.providers.subtitles.base import ScriptSubtitleProvider, WordTiming
from backend.providers.tts.base import read_wav
from backend.providers.tts.mock import MockTTSProvider
from backend.services.music.service import mix_audio
from backend.services.subtitles.service import build_cues, write_srt
from backend.services.voice.service import VoiceService, apply_pronunciations
from backend.tests.conftest import PIPER_VOICE, piper_installed

NARRATION = ("Honey bees visit about two million flowers to make one pound of honey. Each bee makes only a "
             "twelfth of a teaspoon in its whole life! Isn't that amazing?")


def test_voice_service_segments_and_duration(tmp_path):
    result = VoiceService(MockTTSProvider()).synthesize(NARRATION, "mock-voice", 1.0, tmp_path, "scene")
    assert result.path.exists() and len(result.segments) == 3
    starts = [s["start"] for s in result.segments]
    assert starts == sorted(starts) and result.segments[-1]["end"] <= result.duration + 1e-3
    samples, sr = read_wav(result.path)
    assert samples.size / sr == pytest.approx(result.duration, abs=0.01)
    faster = VoiceService(MockTTSProvider()).synthesize(NARRATION, "mock-voice", 1.25, tmp_path, "fast")
    assert faster.duration < result.duration
    assert faster.text_hash != result.text_hash


def test_pronunciation_lexicon():
    lex = {"AI": "A.I.", "&": "and", "GIF": "jif"}
    assert apply_pronunciations("AI & GIF art, not AIR", lex) == "A.I. and jif art, not AIR"


@pytest.mark.skipif(not piper_installed(), reason="Piper voice not installed")
def test_piper_real_voice(tmp_path):
    from pathlib import Path

    from backend.providers.tts.piper import PiperTTSProvider

    voices_dir = Path(__file__).resolve().parents[3] / "models" / "voices"
    tts = PiperTTSProvider(voices_dir)
    assert PIPER_VOICE in [v.id for v in tts.list_voices()]
    result = VoiceService(tts).synthesize(NARRATION, PIPER_VOICE, 1.0, tmp_path, "piper")
    assert 5 < result.duration < 20
    samples, _ = read_wav(result.path)
    assert np.abs(samples).max() > 0.1  # audible speech, not silence


def test_script_aligner_and_cue_limits():
    segments = [{"text": "One two three four five six seven eight nine ten.", "start": 0.0, "end": 4.0},
                {"text": "Short end.", "start": 4.3, "end": 5.0}]
    words = ScriptSubtitleProvider().align(segments, None)
    assert len(words) == 12 and words[0].start == 0.0 and words[9].end == pytest.approx(4.0)
    assert all(w.end > w.start for w in words)
    vertical = build_cues(words, "9:16")
    landscape = build_cues(words, "16:9")
    assert all(len(c["words"]) <= 4 for c in vertical)
    assert all(len(c["words"]) <= 7 for c in landscape)
    assert len(vertical) > len(landscape)
    assert vertical[-1]["text"] == "Short end."  # sentence boundary starts a new cue
    for a, b in zip(landscape, landscape[1:]):
        assert a["end"] <= b["start"] + 1e-6


def test_srt_format(tmp_path):
    path = write_srt([(0.5, 2.25, "Hello there"), (3661.0, 3662.5, "An hour later")], tmp_path / "x.srt")
    text = path.read_text()
    assert "1\n00:00:00,500 --> 00:00:02,250\nHello there\n" in text
    assert "2\n01:01:01,000 --> 01:01:02,500\nAn hour later\n" in text


def _tone_wav(path, seconds, freq=440.0, sr=22050, amp=0.5):
    t = np.arange(int(seconds * sr)) / sr
    pcm = (amp * np.sin(2 * np.pi * freq * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def test_music_ducks_under_narration_and_fades(env, tmp_path):
    voice = _tone_wav(tmp_path / "v.wav", 2.0, 600)
    music = _tone_wav(tmp_path / "m.wav", 3.0, 150, amp=0.8)
    out = tmp_path / "mix.wav"
    info = mix_audio(10.0, [(voice, 4.0)], music, 0.5, out)
    assert info["narration_intervals"] and info["narration_intervals"][0][0] == pytest.approx(4.0, abs=0.01)
    samples, sr = read_wav(out)
    assert samples.size / sr == pytest.approx(10.0, abs=0.01)
    no_voice = MusicOnly(music, tmp_path)
    rms = lambda a, b: float(np.sqrt(np.mean(no_voice[int(a * sr):int(b * sr)] ** 2)))  # noqa: E731
    assert rms(4.5, 5.5) < 0.5 * rms(2.0, 3.0)  # music is ducked while narration plays
    assert rms(0.0, 0.1) < rms(2.0, 3.0)  # fade-in
    assert rms(9.9, 10.0) < 0.3 * rms(2.0, 3.0)  # fade-out


def MusicOnly(music, tmp_path):  # noqa: N802 — helper returning the music bed alone with ducking applied
    silent = _tone_wav(tmp_path / "silent.wav", 2.0, 600, amp=0.0)
    out = tmp_path / "music_only.wav"
    mix_audio(10.0, [(silent, 4.0)], music, 0.5, out)
    samples, _ = read_wav(out)
    return samples


def test_word_timing_dict():
    assert WordTiming("hi", 0.12345, 0.5).to_dict() == {"text": "hi", "start": 0.123, "end": 0.5}
