"""Visual style presets, transitions, motions and output-size helpers."""
from __future__ import annotations

from typing import Any

STYLES: dict[str, dict[str, Any]] = {
    "cinematic": {
        "label": "Cinematic",
        "description": "Moody contrast, soft vignette, slow camera moves and fades.",
        "palette": {"bg1": "#0f172a", "bg2": "#1e293b", "accent": "#f59e0b", "text": "#ffffff"},
        "grade": "eq=contrast=1.07:saturation=0.9:gamma=0.98,vignette=angle=PI/6",
        "transition": "fade", "transitions": ["fade", "dissolve", "fadeblack", "smoothleft"],
        "motion_strength": 0.12, "title_font": "serif", "font": "bold",
        "caption": {"color": "#ffffff", "highlight": "#fbbf24", "box": False, "stroke": 0.09},
    },
    "vibrant": {
        "label": "Vibrant",
        "description": "Punchy colours, snappy slides and bold captions for social feeds.",
        "palette": {"bg1": "#7c3aed", "bg2": "#db2777", "accent": "#facc15", "text": "#ffffff"},
        "grade": "eq=contrast=1.05:saturation=1.25",
        "transition": "slideleft", "transitions": ["slideleft", "zoomin", "wipeleft", "circleopen", "slideup"],
        "motion_strength": 0.16, "title_font": "heavy", "font": "heavy",
        "caption": {"color": "#ffffff", "highlight": "#facc15", "box": False, "stroke": 0.12, "uppercase": True},
    },
    "minimal": {
        "label": "Minimal",
        "description": "Clean and calm: neutral grade, gentle dissolves, boxed captions.",
        "palette": {"bg1": "#f8fafc", "bg2": "#e2e8f0", "accent": "#0f172a", "text": "#0f172a"},
        "grade": "eq=contrast=1.0:saturation=0.95",
        "transition": "dissolve", "transitions": ["dissolve", "fade"],
        "motion_strength": 0.08, "title_font": "bold", "font": "bold",
        "caption": {"color": "#ffffff", "highlight": "#93c5fd", "box": True, "stroke": 0.0},
    },
    "documentary": {
        "label": "Documentary",
        "description": "Natural colour, steady pans, lower-third titles.",
        "palette": {"bg1": "#1c1917", "bg2": "#44403c", "accent": "#84cc16", "text": "#fafaf9"},
        "grade": "eq=contrast=1.03:saturation=1.0",
        "transition": "fade", "transitions": ["fade", "wiperight", "fadeblack"],
        "motion_strength": 0.1, "title_font": "serif", "font": "bold",
        "caption": {"color": "#fafaf9", "highlight": "#bef264", "box": True, "stroke": 0.0},
    },
    "dark": {
        "label": "Dark & Dramatic",
        "description": "Low-key grade, strong vignette, fade-through-black transitions.",
        "palette": {"bg1": "#030712", "bg2": "#111827", "accent": "#ef4444", "text": "#f9fafb"},
        "grade": "eq=contrast=1.12:brightness=-0.03:saturation=0.8,vignette=angle=PI/4.5",
        "transition": "fadeblack", "transitions": ["fadeblack", "fade", "hblur"],
        "motion_strength": 0.14, "title_font": "heavy", "font": "heavy",
        "caption": {"color": "#f9fafb", "highlight": "#f87171", "box": False, "stroke": 0.1},
    },
}

TRANSITIONS: dict[str, str] = {
    "cut": "Cut", "fade": "Fade", "fadeblack": "Fade through black", "fadewhite": "Fade through white",
    "dissolve": "Dissolve", "wipeleft": "Wipe left", "wiperight": "Wipe right", "slideleft": "Slide left",
    "slideright": "Slide right", "slideup": "Slide up", "smoothleft": "Smooth left", "circleopen": "Circle open",
    "radial": "Radial", "zoomin": "Zoom in", "hblur": "Blur", "pixelize": "Pixelize",
}

MOTIONS: dict[str, str] = {
    "auto": "Auto", "zoom_in": "Zoom in", "zoom_out": "Zoom out", "pan_left": "Pan left",
    "pan_right": "Pan right", "pan_up": "Pan up", "pan_down": "Pan down", "static": "Static",
}
AUTO_MOTION_CYCLE = ["zoom_in", "pan_right", "zoom_out", "pan_left", "zoom_in", "pan_up"]

ASPECT_RATIOS = {"9:16": "Vertical (Shorts, Reels, TikTok)", "16:9": "Landscape (YouTube)", "1:1": "Square (feeds)"}
RESOLUTIONS = [480, 720, 1080]

DEFAULT_CAPTION_STYLE: dict[str, Any] = {
    "mode": "phrase",  # phrase | word (karaoke-style highlight)
    "position": "bottom",  # bottom | center | top
    "font": "",  # empty = style default; or heavy | bold | serif | regular | /path/to/font.ttf
    "size": 1.0,  # multiplier on the automatic size
    "color": "",  # empty = style default
    "highlight": "",
    "box": None,  # None = style default
    "uppercase": None,
}


def get_style(name: str) -> dict[str, Any]:
    return STYLES.get(name) or STYLES["cinematic"]


def output_size(aspect_ratio: str, short_side: int = 720) -> tuple[int, int]:
    short_side = int(short_side) - int(short_side) % 2
    if aspect_ratio == "9:16":
        long_side = int(round(short_side * 16 / 9))
        return short_side, long_side + long_side % 2
    if aspect_ratio == "1:1":
        return short_side, short_side
    long_side = int(round(short_side * 16 / 9))
    return long_side + long_side % 2, short_side


def orientation_for(aspect_ratio: str) -> str:
    return {"9:16": "vertical", "1:1": "square"}.get(aspect_ratio, "horizontal")


def resolve_caption_style(style_name: str, overrides: dict[str, Any] | None) -> dict[str, Any]:
    style = get_style(style_name)
    merged = {**DEFAULT_CAPTION_STYLE, **(overrides or {})}
    base = style["caption"]
    return {
        "mode": merged["mode"] if merged["mode"] in ("phrase", "word") else "phrase",
        "position": merged["position"] if merged["position"] in ("bottom", "center", "top") else "bottom",
        "font": merged["font"] or style["font"],
        "size": float(merged.get("size") or 1.0),
        "color": merged["color"] or base["color"],
        "highlight": merged["highlight"] or base["highlight"],
        "box": base["box"] if merged["box"] is None else bool(merged["box"]),
        "uppercase": base.get("uppercase", False) if merged["uppercase"] is None else bool(merged["uppercase"]),
        "stroke": base.get("stroke", 0.08),
    }
