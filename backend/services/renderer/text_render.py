"""Pillow-based rendering of captions, text overlays, title cards and placeholder visuals.

Text is drawn into transparent full-frame PNGs that FFmpeg composites with the `overlay`
filter. This avoids depending on FFmpeg being built with libass/freetype (Homebrew's
default FFmpeg build has neither `subtitles` nor `drawtext`).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from backend.config import ROOT_DIR

SUPP = "/System/Library/Fonts/Supplemental"
FONT_CANDIDATES: dict[str, list[str]] = {
    "heavy": [f"{SUPP}/Arial Black.ttf", f"{SUPP}/Impact.ttf", f"{SUPP}/Arial Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "bold": [f"{SUPP}/Arial Bold.ttf", f"{SUPP}/Verdana Bold.ttf", f"{SUPP}/Trebuchet MS Bold.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "serif": [f"{SUPP}/Georgia Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
              f"{SUPP}/Arial Bold.ttf"],
    "regular": [f"{SUPP}/Arial.ttf", f"{SUPP}/Verdana.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "devanagari": [f"{SUPP}/Devanagari Sangam MN.ttc", "/System/Library/Fonts/Kohinoor.ttc",
                   f"{SUPP}/DevanagariMT.ttc", f"{SUPP}/Arial Unicode.ttf"],
    "unicode": [f"{SUPP}/Arial Unicode.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}
CUSTOM_FONTS_DIR = ROOT_DIR / "assets" / "fonts"


def hex_to_rgb(value: str, default: tuple[int, int, int] = (255, 255, 255)) -> tuple[int, int, int]:
    v = (value or "").lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
    except (ValueError, IndexError):
        return default


@lru_cache(maxsize=64)
def find_font_path(role: str, language: str = "en") -> str | None:
    if role and (role.endswith((".ttf", ".otf", ".ttc"))):
        p = Path(role)
        if not p.is_absolute():
            p = CUSTOM_FONTS_DIR / role
        if p.exists():
            return str(p)
    roles = ["devanagari"] if language.startswith(("hi", "mr", "ne")) else []
    roles += [role if role in FONT_CANDIDATES else "bold", "bold", "unicode"]
    for r in roles:
        for path in FONT_CANDIDATES.get(r, []):
            if Path(path).exists():
                return path
    return None


@lru_cache(maxsize=128)
def load_font(role: str, size: int, language: str = "en") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = find_font_path(role, language)
    if path:
        return ImageFont.truetype(path, size=max(8, size))
    return ImageFont.load_default(size=max(8, size))


def _text_width(font, text: str) -> float:
    return float(font.getlength(text))


def wrap_words(words: list[str], font, max_width: float, max_lines: int = 3) -> list[list[str]]:
    lines: list[list[str]] = []
    current: list[str] = []
    for w in words:
        trial = " ".join(current + [w])
        if current and _text_width(font, trial) > max_width:
            lines.append(current)
            current = [w]
        else:
            current.append(w)
    if current:
        lines.append(current)
    if len(lines) > max_lines:  # squeeze overflow into the last line
        lines = lines[:max_lines - 1] + [sum(lines[max_lines - 1:], [])]
    return lines


def _fit_font(role: str, size: int, language: str, words: list[str], max_width: float, max_lines: int):
    """Shrink the font until the text fits in ``max_lines`` lines within ``max_width``."""
    while True:
        font = load_font(role, size, language)
        lines = wrap_words(words, font, max_width, max_lines=99)
        widest = max((_text_width(font, " ".join(ln)) for ln in lines), default=0)
        if (len(lines) <= max_lines and widest <= max_width) or size <= 14:
            return font, wrap_words(words, font, max_width, max_lines), size
        size = int(size * 0.9)


def _shadow_layer(size: tuple[int, int], draw_fn, radius: float) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer))
    return layer.filter(ImageFilter.GaussianBlur(radius))


# --------------------------------------------------------------------------- captions

def caption_font_size(width: int, height: int, scale: float) -> int:
    base = width * 0.066 if height > width else (min(width, height) * 0.062)
    return int(base * scale)


def caption_anchor_y(width: int, height: int, position: str) -> float:
    if position == "top":
        return height * 0.15
    if position == "center":
        return height * 0.5
    return height * (0.74 if height > width else 0.84)


def render_caption_png(words: list[str], active_index: int | None, width: int, height: int,
                       style: dict[str, Any], language: str, out_path: Path) -> Path:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if not words:
        img.save(out_path, optimize=False, compress_level=1)
        return out_path
    display = [w.upper() for w in words] if style.get("uppercase") else list(words)
    size = caption_font_size(width, height, style.get("size", 1.0))
    max_w = width * 0.86
    font, lines, size = _fit_font(style["font"], size, language, display, max_w, max_lines=2)
    line_h = size * 1.22
    block_h = line_h * len(lines)
    cy = caption_anchor_y(width, height, style.get("position", "bottom"))
    top = cy - block_h / 2
    color = hex_to_rgb(style["color"]) + (255,)
    highlight = hex_to_rgb(style["highlight"]) + (255,)
    stroke = int(round(size * float(style.get("stroke", 0.08))))
    space = _text_width(font, " ")

    layout: list[tuple[float, float, str, int]] = []  # x, y, word, global index
    idx = 0
    for li, line in enumerate(lines):
        lw = _text_width(font, " ".join(line))
        x = (width - lw) / 2
        y = top + li * line_h
        for w in line:
            layout.append((x, y, w, idx))
            x += _text_width(font, w) + space
            idx += 1

    draw = ImageDraw.Draw(img)
    if style.get("box"):
        pad_x, pad_y = size * 0.45, size * 0.22
        for li, line in enumerate(lines):
            lw = _text_width(font, " ".join(line))
            x0 = (width - lw) / 2 - pad_x
            y0 = top + li * line_h - pad_y * 0.6
            draw.rounded_rectangle([x0, y0, x0 + lw + 2 * pad_x, y0 + line_h + pad_y * 0.4],
                                   radius=size * 0.25, fill=(0, 0, 0, 150))
    else:
        def _shadow(d: ImageDraw.ImageDraw) -> None:
            for x, y, w, _ in layout:
                d.text((x + size * 0.04, y + size * 0.07), w, font=font, fill=(0, 0, 0, 190),
                       stroke_width=stroke, stroke_fill=(0, 0, 0, 190))
        img = Image.alpha_composite(img, _shadow_layer((width, height), _shadow, radius=max(2, size * 0.08)))
        draw = ImageDraw.Draw(img)

    for x, y, w, i in layout:
        fill = highlight if active_index is not None and i == active_index else color
        draw.text((x, y), w, font=font, fill=fill, stroke_width=stroke if not style.get("box") else 0,
                  stroke_fill=(0, 0, 0, 255))
    img.save(out_path, optimize=False, compress_level=1)
    return out_path


def build_caption_track(cues: list[dict[str, Any]], width: int, height: int, style: dict[str, Any],
                        language: str, offset: float, clip_duration: float, out_dir: Path) -> Path | None:
    """Render caption states as PNGs and write an ffconcat playlist with exact durations.

    ``cues`` times are relative to the narration start; ``offset`` is when narration starts in the clip.
    """
    if not cues:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    blank = render_caption_png([], None, width, height, style, language, out_dir / "blank.png")
    events: list[tuple[float, float, Path]] = []  # start, end, png
    n = 0
    for cue in cues:
        words = [w["text"] for w in cue["words"]] if cue.get("words") else cue["text"].split()
        if style.get("mode") == "word" and cue.get("words"):
            for wi, w in enumerate(cue["words"]):
                start = w["start"]
                end = cue["words"][wi + 1]["start"] if wi + 1 < len(cue["words"]) else cue["end"]
                png = render_caption_png(words, wi, width, height, style, language, out_dir / f"cap_{n:04d}.png")
                events.append((start + offset, end + offset, png))
                n += 1
        else:
            png = render_caption_png(words, None, width, height, style, language, out_dir / f"cap_{n:04d}.png")
            events.append((cue["start"] + offset, cue["end"] + offset, png))
            n += 1

    lines = ["ffconcat version 1.0"]
    t = 0.0
    for start, end, png in events:
        start = max(start, t)
        end = min(max(end, start + 0.05), clip_duration)
        if start >= clip_duration:
            break
        if start - t > 0.001:
            lines += [f"file '{blank.as_posix()}'", f"duration {start - t:.3f}"]
        lines += [f"file '{png.as_posix()}'", f"duration {end - start:.3f}"]
        t = end
    if clip_duration - t > 0.001:
        lines += [f"file '{blank.as_posix()}'", f"duration {clip_duration - t:.3f}"]
    lines.append(f"file '{blank.as_posix()}'")  # concat demuxer ignores the last duration
    playlist = out_dir / "captions.ffconcat"
    playlist.write_text("\n".join(lines) + "\n")
    return playlist


# --------------------------------------------------------------------------- overlays & cards

def render_text_overlay(text: str, width: int, height: int, style_preset: dict[str, Any], language: str,
                        out_path: Path, position: str = "top") -> Path:
    """Scene headline: accent bar + bold text on a translucent panel. At the top by default; in the lower
    third ("lower") when burned-in captions occupy the top of the frame."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    vertical = height > width
    size = int((width * 0.06) if vertical else (height * 0.055))
    max_w = width * (0.84 if vertical else 0.6)
    font, lines, size = _fit_font(style_preset["font"], size, language, text.split(), max_w, max_lines=2)
    line_h = size * 1.2
    text_w = max(_text_width(font, " ".join(ln)) for ln in lines)
    pad = size * 0.5
    box_w, box_h = text_w + pad * 2 + size * 0.25, line_h * len(lines) + pad * 1.2
    x0 = (width - box_w) / 2 if vertical else width * 0.05
    y0 = height * 0.08 if position != "lower" else height * (0.70 if vertical else 0.66) - box_h
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=size * 0.3, fill=(10, 10, 15, 165))
    accent = hex_to_rgb(style_preset["palette"]["accent"])
    draw.rounded_rectangle([x0, y0, x0 + size * 0.22, y0 + box_h], radius=size * 0.1, fill=accent + (255,))
    for i, line in enumerate(lines):
        draw.text((x0 + pad + size * 0.25, y0 + pad * 0.55 + i * line_h), " ".join(line), font=font,
                  fill=(255, 255, 255, 255))
    img.save(out_path, compress_level=1)
    return out_path


def gradient_background(width: int, height: int, c1: str, c2: str) -> Image.Image:
    a, b = np.array(hex_to_rgb(c1), dtype=np.float32), np.array(hex_to_rgb(c2), dtype=np.float32)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    t = (xx / max(width - 1, 1) * 0.4 + yy / max(height - 1, 1) * 0.6)[..., None]
    arr = a * (1 - t) + b * t
    # soft radial light for depth
    cx, cy = width * 0.3, height * 0.3
    r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(width, height)
    arr += (np.clip(0.6 - r, 0, 0.6) * 60)[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def make_card_background(width: int, height: int, style_preset: dict[str, Any], source: Path | None,
                         out_path: Path) -> Path:
    """Blurred, darkened still from the video's own media, or a style gradient."""
    scale = 2  # oversize so the zoom/pan stays sharp
    w2, h2 = width * scale // 2 * 2, height * scale // 2 * 2
    img: Image.Image | None = None
    if source and source.exists():
        try:
            with Image.open(source) as src:
                img = ImageOps.fit(src.convert("RGB"), (w2, h2), Image.Resampling.LANCZOS)
            img = img.filter(ImageFilter.GaussianBlur(radius=w2 * 0.012))
            img = ImageEnhance.Brightness(img).enhance(0.45)
        except OSError:
            img = None
    if img is None:
        pal = style_preset["palette"]
        img = gradient_background(w2, h2, pal["bg1"], pal["bg2"])
    img.save(out_path, quality=92)
    return out_path


def render_title_overlay(title: str, subtitle: str, width: int, height: int, style_preset: dict[str, Any],
                         language: str, out_path: Path, footer: str = "") -> Path:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    vertical = height > width
    size = int(width * 0.095) if vertical else int(height * 0.1)
    max_w = width * 0.84
    font, lines, size = _fit_font(style_preset.get("title_font", "bold"), size, language, title.split(),
                                  max_w, max_lines=3)
    sub_font = load_font("regular", int(size * 0.42), language)
    sub_lines = wrap_words(subtitle.split(), sub_font, max_w, max_lines=2) if subtitle else []
    line_h, sub_h = size * 1.15, size * 0.42 * 1.35
    block = line_h * len(lines) + (size * 0.6 + sub_h * len(sub_lines) if sub_lines else 0)
    top = (height - block) / 2
    accent = hex_to_rgb(style_preset["palette"]["accent"])

    def _shadow(d: ImageDraw.ImageDraw) -> None:
        for i, ln in enumerate(lines):
            t = " ".join(ln)
            d.text(((width - _text_width(font, t)) / 2 + 3, top + i * line_h + 5), t, font=font, fill=(0, 0, 0, 200))

    img = Image.alpha_composite(img, _shadow_layer((width, height), _shadow, radius=max(3, size * 0.1)))
    draw = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        t = " ".join(ln)
        draw.text(((width - _text_width(font, t)) / 2, top + i * line_h), t, font=font, fill=(255, 255, 255, 255))
    y = top + line_h * len(lines) + size * 0.25
    bar_w = size * 1.6
    draw.rounded_rectangle([(width - bar_w) / 2, y, (width + bar_w) / 2, y + size * 0.09], radius=4,
                           fill=accent + (255,))
    y += size * 0.35
    for ln in sub_lines:
        t = " ".join(ln)
        draw.text(((width - _text_width(sub_font, t)) / 2, y), t, font=sub_font, fill=(235, 235, 235, 255))
        y += sub_h
    if footer:
        f_font = load_font("regular", max(12, int(min(width, height) * 0.024)), language)
        f_lines = wrap_words(footer.split(), f_font, width * 0.9, max_lines=3)
        fy = height - height * 0.05 - len(f_lines) * f_font.size * 1.3
        for ln in f_lines:
            t = " ".join(ln)
            draw.text(((width - _text_width(f_font, t)) / 2, fy), t, font=f_font, fill=(220, 220, 220, 230))
            fy += f_font.size * 1.3
    img.save(out_path, compress_level=1)
    return out_path


def render_placeholder_visual(text: str, width: int, height: int, style_preset: dict[str, Any],
                              language: str, out_path: Path) -> Path:
    """Typographic card used when no relevant stock media was found (flagged for review in the UI)."""
    pal = style_preset["palette"]
    w2, h2 = width * 2, height * 2
    img = gradient_background(w2, h2, pal["bg1"], pal["bg2"]).convert("RGBA")
    deco = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    d = ImageDraw.Draw(deco)
    accent = hex_to_rgb(pal["accent"])
    for i in range(5):
        r = min(w2, h2) * (0.25 + 0.15 * i)
        d.ellipse([w2 * 0.85 - r, h2 * 0.15 - r, w2 * 0.85 + r, h2 * 0.15 + r], outline=accent + (40,),
                  width=max(2, int(min(w2, h2) * 0.004)))
    img = Image.alpha_composite(img, deco)
    words = (text or "").split()[:8]
    if words:
        size = int(min(w2, h2) * 0.11)
        font, lines, size = _fit_font(style_preset.get("title_font", "bold"), size, language, words, w2 * 0.8, 3)
        draw = ImageDraw.Draw(img)
        line_h = size * 1.15
        top = (h2 - line_h * len(lines)) / 2
        color = hex_to_rgb(pal["text"])
        for i, ln in enumerate(lines):
            t = " ".join(ln)
            draw.text(((w2 - _text_width(font, t)) / 2, top + i * line_h), t, font=font, fill=color + (255,))
    img.convert("RGB").save(out_path, quality=92)
    return out_path
