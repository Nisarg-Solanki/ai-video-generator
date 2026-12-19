"""Timeline maths shared by rendering, audio mixing and subtitle export.

Clip k starts at start[k] = start[k-1] + duration[k-1] - transition_in[k]; transitions overlap
neighbouring clips. Narration for a scene begins ``narration_offset`` seconds into its clip and
each clip is long enough that its narration ends before the outgoing transition begins.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

INTRO_DURATION = 3.0
OUTRO_DURATION = 3.5
LEAD = 0.35
TAIL = 0.45
MIN_SCENE = 2.0
DEFAULT_TRANSITION = 0.5


@dataclass
class TimelineInput:
    kind: str  # intro | scene | outro
    scene_id: str | None = None
    narration_duration: float = 0.0
    transition: str = "fade"
    transition_duration: float = DEFAULT_TRANSITION
    duration_override: float | None = None
    extra_hold: float = 0.0


@dataclass
class TimelineItem:
    kind: str
    scene_id: str | None
    index: int
    start: float
    duration: float
    transition_in: str
    transition_duration: float
    narration_offset: float
    narration_duration: float

    @property
    def end(self) -> float:
        return self.start + self.duration

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["end"] = round(self.end, 3)
        return d


def compute_timeline(inputs: list[TimelineInput]) -> tuple[list[TimelineItem], float]:
    n = len(inputs)
    if n == 0:
        return [], 0.0
    t_in = []
    for k, inp in enumerate(inputs):
        if k == 0 or inp.transition == "cut":
            t_in.append(0.0)
        else:
            t_in.append(min(max(inp.transition_duration, 0.2), 1.5))
    items: list[TimelineItem] = []
    start = 0.0
    for k, inp in enumerate(inputs):
        t_out = t_in[k + 1] if k + 1 < n else 0.0
        if inp.kind == "intro":
            duration, offset = INTRO_DURATION + t_out, 0.0
        elif inp.kind == "outro":
            duration, offset = OUTRO_DURATION + t_in[k] * 0.5, 0.0
        else:
            offset = max(LEAD, t_in[k] * 0.6)
            needed = offset + inp.narration_duration + TAIL + inp.extra_hold + t_out
            duration = max(needed, MIN_SCENE + t_out, inp.duration_override or 0.0)
        # a transition may not take more than 45% of either neighbour
        if k > 0:
            t_in[k] = min(t_in[k], 0.45 * duration, 0.45 * items[-1].duration)
            start = items[-1].start + items[-1].duration - t_in[k]
        items.append(TimelineItem(
            kind=inp.kind, scene_id=inp.scene_id, index=k, start=round(start, 3), duration=round(duration, 3),
            transition_in=inp.transition if k > 0 and t_in[k] > 0 else "cut",
            transition_duration=round(t_in[k], 3), narration_offset=round(offset, 3),
            narration_duration=round(inp.narration_duration, 3)))
    total = items[-1].start + items[-1].duration
    return items, round(total, 3)
