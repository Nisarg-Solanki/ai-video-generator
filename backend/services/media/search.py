"""Media search & selection across providers with relevance scoring and de-duplication.

A candidate is only auto-selected when its tags/title share words with the scene keywords
(score >= min_relevance). If nothing relevant is found the scene is flagged for manual review
instead of silently using unrelated footage.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Iterable

from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.utils.errors import AppError, TransientError
from backend.utils.text import STOPWORDS, normalize_token, words

log = logging.getLogger(__name__)
MAX_CALLS_PER_SCENE = 8


def _tokens(texts: Iterable[str]) -> set[str]:
    out = set()
    for t in texts:
        for w in words(t):
            lw = w.lower()
            if len(lw) > 2 and lw not in STOPWORDS:
                out.add(normalize_token(lw))
    return out


def relevance(candidate: MediaCandidate, keywords: list[str], query: str, orientation: str,
              target_short_side: int = 720) -> float:
    kw = _tokens(keywords)
    cand = _tokens(candidate.tags + [candidate.title])
    if not kw:
        return 0.3
    if not cand:
        return 0.0
    overlap = len(kw & cand) / min(len(kw), 3)
    q = _tokens([query])
    q_overlap = len(q & cand) / len(q) if q else 0.0
    score = 0.7 * min(overlap, 1.0) + 0.3 * q_overlap
    if score <= 0:
        return 0.0
    w, h = candidate.width, candidate.height
    if w and h:
        cand_orient = "vertical" if h > w * 1.05 else ("square" if abs(w - h) <= 0.05 * w else "horizontal")
        if cand_orient == orientation:
            score += 0.05
        if min(w, h) >= target_short_side:
            score += 0.05
    return round(min(score, 1.0), 3)


@dataclass
class SceneMediaResult:
    candidate: MediaCandidate | None
    notes: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)


class MediaSearchService:
    def __init__(self, providers: list[MediaProvider], min_relevance: float = 0.2, target_short_side: int = 720):
        self.providers = providers
        self.min_relevance = min_relevance
        self.target_short_side = target_short_side
        self.failed: dict[str, str] = {}  # provider -> reason, skipped for the rest of this run

    def search(self, query: str, media_type: str, orientation: str, provider: str | None = None,
               per_page: int = 20, keywords: list[str] | None = None) -> tuple[list[MediaCandidate], list[str]]:
        """Manual search for the media picker; returns (candidates sorted by relevance, errors)."""
        results: list[MediaCandidate] = []
        errors: list[str] = []
        for p in self.providers:
            if provider and p.name != provider:
                continue
            if (media_type == "video" and not p.supports_videos) or (media_type == "image" and not p.supports_images):
                continue
            try:
                found = p.search(query, media_type, orientation, per_page)
            except AppError as exc:
                errors.append(f"{p.name}: {exc.message}")
                continue
            for c in found:
                c.score = relevance(c, keywords or [query], query, orientation, self.target_short_side)
            results.extend(found)
        results.sort(key=lambda c: c.score, reverse=True)
        return results, errors

    @staticmethod
    def build_queries(keywords: list[str], topic_keywords: list[str]) -> list[str]:
        queries: list[str] = []
        kws = [k for k in keywords if k.strip()]
        if len(kws) >= 2 and len((kws[0] + " " + kws[1]).split()) <= 3:
            queries.append(f"{kws[0]} {kws[1]}")
        queries += kws
        if topic_keywords:
            queries.append(" ".join(topic_keywords[:2]))
        seen, out = set(), []
        for q in queries:
            q = " ".join(q.split()[:4])
            if q and q.lower() not in seen:
                seen.add(q.lower())
                out.append(q)
        return out[:5]

    def find_for_scene(self, keywords: list[str], preferred_type: str, orientation: str,
                       exclude: set[tuple[str, str]], topic_keywords: list[str] | None = None) -> SceneMediaResult:
        result = SceneMediaResult(None)
        queries = self.build_queries(keywords, topic_keywords or [])
        result.queries = queries
        types = [preferred_type, "image" if preferred_type == "video" else "video"]
        calls = 0
        if not self.providers:
            result.notes.append("No stock media provider is configured (add a Pixabay key in Settings).")
            return result
        for mtype in types:
            for q in queries:
                best: MediaCandidate | None = None
                for p in self.providers:
                    if p.name in self.failed or calls >= MAX_CALLS_PER_SCENE:
                        continue
                    if (mtype == "video" and not p.supports_videos) or (mtype == "image" and not p.supports_images):
                        continue
                    try:
                        calls += 1
                        found = p.search(q, mtype, orientation, per_page=20)
                    except TransientError as exc:
                        result.notes.append(f"{p.name}: {exc.message}")
                        self.failed[p.name] = exc.message
                        continue
                    except AppError as exc:
                        result.notes.append(f"{p.name}: {exc.message}")
                        self.failed[p.name] = exc.message
                        continue
                    for c in found:
                        if (c.provider, c.provider_id) in exclude:
                            continue
                        c.score = relevance(c, keywords + [q], q, orientation, self.target_short_side)
                        if c.score >= self.min_relevance and (best is None or c.score > best.score):
                            best = c
                    if best is not None and best.score >= 0.6:
                        break  # good enough; save API calls
                if best is not None:
                    result.candidate = best
                    return result
        if not result.notes:
            result.notes.append(f"No relevant stock media found for: {', '.join(queries) or 'no keywords'}")
        return result
