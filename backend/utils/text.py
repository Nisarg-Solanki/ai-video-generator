"""Text helpers: sentence splitting, cleanup, keyword extraction, word counts."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any, Iterable

STOPWORDS = set("""
a about above after again against all also am an and any are aren't as at be because been before being below
between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each even
ever every few for from further get gets got had hadn't has hasn't have haven't having he he'd he'll he's her here
here's hers herself him himself his how how's however i i'd i'll i'm i've if in into is isn't it it's its itself
just know let's like made make makes many may me might more most much must mustn't my myself new no nor not now of
off often on once one only or other ought our ours ourselves out over own really right same say says see seen
shan't she she'd she'll she's should shouldn't so some still such take than that that's the their theirs them
themselves then there there's these they they'd they'll they're they've thing things think this those though
through to today too under until up upon us use used using very want was wasn't way we we'd we'll we're we've
well were weren't what what's when when's where where's whether which while who who's whom why why's will with
within without won't would wouldn't yet you you'd you'll you're you've your yours yourself yourselves
discover learn imagine ever let video watch world amazing incredible secret secrets truly simply every
""".split())

_SENTENCE_RE = re.compile(r"(?<=[.!?।])[\"')\]]?\s+(?=[\"'(\[]?[A-Z0-9\u0900-\u097F¿¡])")


def words(text: str) -> list[str]:
    return re.findall(r"[\w'’-]+", text, flags=re.UNICODE)


def word_count(text: str) -> int:
    return len(words(text))


def clean_narration(text: str) -> str:
    """Remove markdown, stage directions and speaker labels that LLMs sometimes add."""
    t = text or ""
    t = re.sub(r"\[[^\]]*\]|\([^)]*(music|sound|pause|sfx|scene|cut to)[^)]*\)", " ", t, flags=re.I)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"^\s*(narrator|voice ?over|vo|host|scene \d+)\s*:\s*", "", t, flags=re.I | re.M)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def split_sentences(text: str, max_chars: int = 220) -> list[str]:
    """Split into sentences; break very long sentences at commas/semicolons for TTS stability."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    parts = [p.strip() for p in _SENTENCE_RE.split(text) if p.strip()]
    out: list[str] = []
    for p in parts:
        if len(p) <= max_chars:
            out.append(p)
            continue
        chunk = ""
        for piece in re.split(r"(?<=[,;:—–])\s+", p):
            if chunk and len(chunk) + len(piece) + 1 > max_chars:
                out.append(chunk.strip())
                chunk = piece
            else:
                chunk = f"{chunk} {piece}".strip()
        if chunk:
            out.append(chunk.strip())
    return out


def normalize_token(token: str) -> str:
    t = token.lower().strip("'’-_")
    if len(t) > 4 and t.endswith("ies"):
        t = t[:-3] + "y"
    elif len(t) > 3 and t.endswith("es") and t[-3] in "sxz":
        t = t[:-2]
    elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        t = t[:-1]
    return t


def extract_keywords(text: str, limit: int = 5, extra_stop: Iterable[str] = ()) -> list[str]:
    stop = STOPWORDS | {w.lower() for w in extra_stop}
    counts: Counter[str] = Counter()
    first_seen: dict[str, int] = {}
    for i, w in enumerate(words(text)):
        lw = w.lower().strip("'’")
        if len(lw) < 4 or lw in stop or lw.isdigit():
            continue
        counts[lw] += 1
        first_seen.setdefault(lw, i)
    ranked = sorted(counts, key=lambda k: (-counts[k], first_seen[k]))
    return ranked[:limit]


def stable_hash(data: Any) -> str:
    return hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def truncate_words(text: str, max_words: int) -> str:
    ws = text.split()
    return text if len(ws) <= max_words else " ".join(ws[:max_words])


def slugify(text: str, max_len: int = 60) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (s[:max_len].strip("-")) or "video"
