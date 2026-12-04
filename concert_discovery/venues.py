"""Venue watchlist parsing.

`venues.txt` is a hand-curated, pipe-separated text file (gitignored) so it
stays easy to edit. Each line:

    name | adapter | url [| lat,lon]

Adapters name the site shape ("wp-posts", "promowest", "jsonld-listing",
"jsonld-sitemap", "mrsmalls", "tribe", "squarespace", "capa", "nfl-events",
"rss"). Coordinates are optional; without them the radius filter cannot place
the show.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ADAPTERS = (
    "wp-posts",
    "promowest",
    "jsonld-listing",
    "jsonld-sitemap",
    "jsonld-rendered",
    "calendar-rendered",
    "mrsmalls",
    "tribe",
    "squarespace",
    "capa",
    "nfl-events",
    "rss",
    "rss-rendered",
)


@dataclass(frozen=True, slots=True)
class Venue:
    name: str
    adapter: str
    url: str
    latitude: float | None = None
    longitude: float | None = None


def parse_venues(text: str) -> list[Venue]:
    venues: list[Venue] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            raise ValueError(
                f"venues line {lineno}: expected 'name | adapter | url [| lat,lon]'"
            )
        name, adapter, url = parts[:3]
        if not name or not url:
            raise ValueError(f"venues line {lineno}: name and url are required")
        if adapter not in ADAPTERS:
            raise ValueError(
                f"venues line {lineno}: unknown adapter {adapter!r} "
                f"(expected one of: {', '.join(ADAPTERS)})"
            )
        lat = lon = None
        if len(parts) >= 4 and parts[3]:
            lat, lon = _parse_coords(parts[3], lineno)
        venues.append(Venue(name=name, adapter=adapter, url=url, latitude=lat, longitude=lon))
    return venues


def load_venues(path: str | Path) -> list[Venue]:
    path = Path(path)
    if not path.exists():
        return []
    return parse_venues(path.read_text(encoding="utf-8"))


def _parse_coords(value: str, lineno: int) -> tuple[float, float]:
    # Accept "40.4,-80.0" or "40.4, -80.0".
    cleaned = value.replace(" ", "")
    try:
        lat_s, lon_s = cleaned.split(",", 1)
        return float(lat_s), float(lon_s)
    except ValueError as exc:
        raise ValueError(
            f"venues line {lineno}: coordinates must be 'lat,lon', got {value!r}"
        ) from exc

