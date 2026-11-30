"""MusicBrainz name -> MBID resolver (FOSS, keyless).

This is the stable join key the README calls for. It is used to canonicalize
artist names before querying a concert provider, and is cached on disk so
repeat runs cost one request per newly added artist.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .http import HTTPError, get_json, make_limiter
from .matching import match_rank

BASE = "https://musicbrainz.org/ws/2/artist/"


@dataclass(frozen=True, slots=True)
class Resolved:
    query: str
    mbid: str
    canonical_name: str
    score: int


class MusicBrainzResolver:
    def __init__(
        self,
        cache_path: str | Path | None = None,
        *,
        user_agent: str,
        min_score: int = 80,
        min_interval: float = 1.1,
    ) -> None:
        self.cache_path = Path(cache_path) if cache_path else None
        self.user_agent = user_agent
        self.min_score = min_score
        self._limiter = make_limiter(min_interval)
        self._cache: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        if self.cache_path and self.cache_path.exists():
            try:
                return json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def _save(self) -> None:
        if not self.cache_path:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(self._cache, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def resolve(self, name: str) -> Resolved | None:
        key = name.casefold()
        cached = self._cache.get(key)
        if cached and cached.get("mbid"):
            return Resolved(name, cached["mbid"], cached["canonical_name"], cached["score"])

        try:
            data = self._search(name)
        except Exception:  # noqa: BLE001 - resolution is best-effort; fall back to name
            return None

        best = _pick(data.get("artists", []), name, self.min_score)
        if best is None:
            return None
        resolved = Resolved(name, best["id"], best["name"], best.get("score", 0))
        self._cache[key] = {
            "mbid": resolved.mbid,
            "canonical_name": resolved.canonical_name,
            "score": resolved.score,
        }
        self._save()
        return resolved

    def _search(self, name: str) -> dict:
        """Search with a couple of retries; MusicBrainz 503s under load."""
        last: Exception | None = None
        for attempt in range(3):
            try:
                return get_json(
                    BASE,
                    {"query": f'artist:"{name}"', "fmt": "json", "limit": 5},
                    headers={
                        "User-Agent": self.user_agent,
                        "Accept": "application/json",
                    },
                    limiter=self._limiter,
                )
            except HTTPError as exc:
                last = exc
                if exc.status not in (429, 502, 503, 504):
                    raise
                time.sleep(2 * (attempt + 1))
        assert last is not None
        raise last


def _pick(candidates: list[dict], query: str, min_score: int) -> dict | None:
    """Choose the best candidate, preferring an exact name over containment."""
    best: dict | None = None
    best_key: tuple[int, int] | None = None
    for candidate in candidates:
        score = int(candidate.get("score", 0))
        if score < min_score:
            continue
        rank = match_rank(query, candidate.get("name", ""))
        if rank is None:
            continue
        key = (rank, -score)
        if best_key is None or key < best_key:
            best, best_key = candidate, key
    return best
