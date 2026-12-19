"""Caption cue building and SRT export."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.providers.subtitles.base import SubtitleProvider, WordTiming


def cue_limits(aspect_ratio: str) -> tuple[int, int]:
    """(max words, max characters) per caption cue for the frame shape."""
    if aspect_ratio == "9:16":
        return 4, 24
    if aspect_ratio == "1:1":
        return 5, 30
    return 7, 42


def build_cues(words: list[WordTiming], aspect_ratio: str) -> list[dict[str, Any]]:
    max_words, max_chars = cue_limits(aspect_ratio)
    cues: list[dict[str, Any]] = []
    current: list[WordTiming] = []

    def flush() -> None:
        if current:
            cues.append({"start": current[0].start, "end": current[-1].end,
                         "text": " ".join(w.text for w in current),
                         "words": [w.to_dict() for w in current]})
            current.clear()

    for w in words:
        text_len = len(" ".join(x.text for x in current + [w]))
        if current and (len(current) >= max_words or text_len > max_chars):
            flush()
        current.append(w)
        if w.text.endswith((".", "!", "?", "।")) or (w.text.endswith((",", ";", ":")) and len(current) >= 3):
            flush()
    flush()
    # close tiny gaps so captions don't flicker; enforce a minimum on-screen time
    for i, cue in enumerate(cues):
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else None
        if nxt is not None and 0 < nxt - cue["end"] < 0.3:
            cue["end"] = nxt
        if cue["end"] - cue["start"] < 0.5:
            cue["end"] = cue["start"] + 0.5 if nxt is None else min(cue["start"] + 0.5, max(nxt, cue["end"]))
        cue["start"], cue["end"] = round(cue["start"], 3), round(cue["end"], 3)
    return cues


def scene_cues(provider: SubtitleProvider, segments: list[dict[str, Any]], audio_path: Path | None,
               aspect_ratio: str, language: str) -> list[dict[str, Any]]:
    timings = provider.align(segments, audio_path, language)
    return build_cues(timings, aspect_ratio)


def _ts(seconds: float) -> str:
    ms = int(round(max(seconds, 0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(entries: list[tuple[float, float, str]], path: Path) -> Path:
    lines = []
    for i, (start, end, text) in enumerate(entries, start=1):
        lines += [str(i), f"{_ts(start)} --> {_ts(end)}", text.strip(), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
