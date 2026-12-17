"""Configuration loading (stdlib tomllib + environment overrides)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .geo import Point

DEFAULT_CONFIG_PATH = "config.toml"
DEFAULT_USER_AGENT = "concert-discovery-poc/0.1 (https://github.com/)"
LOCAL_OVERRIDE_NAME = "config.local.toml"


@dataclass(slots=True)
class Home:
    lat: float
    lon: float
    label: str = "home"
    timezone: str = "UTC"
    radius_km: float | None = None

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def point(self) -> Point:
        return Point(self.lat, self.lon)


# A nearby city worth travelling to. Same shape as Home; radius_km falls back
# to `[search] radius_km` when omitted.
Place = Home


@dataclass(slots=True)
class Search:
    radius_km: float = 100.0
    window_days: int = 120


@dataclass(slots=True)
class Config:
    home: Home
    search: Search = field(default_factory=Search)
    provider: str = "feeds"
    artists_path: str = "artists.txt"
    comedians_path: str = "comedians.txt"
    venues_path: str = "venues.txt"
    out_dir: str = "out"
    cache_dir: str = "cache"
    cache_ttl_seconds: float = 3600.0
    fixtures_path: str = "fixtures/events.json"
    travel: list[Place] = field(default_factory=list)
    user_agent: str = DEFAULT_USER_AGENT


def load_config(
    path: str = DEFAULT_CONFIG_PATH,
    *,
    radius_km: float | None = None,
    window_days: int | None = None,
    provider: str | None = None,
    include_local: bool = True,
) -> Config:
    data = _read_toml(path)
    if include_local:
        local = Path(path).with_name(LOCAL_OVERRIDE_NAME)
        if local.exists() and local.resolve() != Path(path).resolve():
            data = _deep_merge(data, _read_toml(str(local)))

    h = data.get("home", {})
    if "lat" not in h or "lon" not in h:
        raise ValueError(f"{path}: [home] needs lat and lon")
    home = Home(
        lat=float(h["lat"]),
        lon=float(h["lon"]),
        label=h.get("label", "home"),
        timezone=h.get("timezone", "UTC"),
        radius_km=_optional_float(h.get("radius_km")),
    )

    travel: list[Place] = []
    for index, place in enumerate(data.get("travel", []), start=1):
        if "lat" not in place or "lon" not in place:
            raise ValueError(f"{path}: [[travel]] #{index} needs lat and lon")
        travel.append(
            Place(
                lat=float(place["lat"]),
                lon=float(place["lon"]),
                label=place.get("label", f"travel {index}"),
                timezone=place.get("timezone", home.timezone),
                radius_km=_optional_float(place.get("radius_km")),
            )
        )

    s = data.get("search", {})
    search = Search(
        radius_km=float(s.get("radius_km", 100)),
        window_days=int(s.get("window_days", 120)),
    )
    if radius_km is not None:
        search.radius_km = radius_km
    if window_days is not None:
        search.window_days = window_days

    files = data.get("files", {})
    cache = data.get("cache", {})
    cfg = Config(
        home=home,
        search=search,
        provider=provider or data.get("provider", {}).get("name", "ticketmaster"),
        artists_path=files.get("artists", "artists.txt"),
        comedians_path=files.get("comedians", "comedians.txt"),
        venues_path=files.get("venues", "venues.txt"),
        out_dir=files.get("out_dir", "out"),
        cache_dir=files.get("cache_dir", "cache"),
        cache_ttl_seconds=float(cache.get("ttl_seconds", 3600)),
        fixtures_path=files.get("fixtures", "fixtures/events.json"),
        travel=travel,
        user_agent=data.get("http", {}).get("user_agent", DEFAULT_USER_AGENT),
    )
    return cfg


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def ticketmaster_key() -> str | None:
    return os.environ.get("TICKETMASTER_API_KEY") or os.environ.get("TM_API_KEY")


def _read_toml(path: str | Path) -> dict[str, Any]:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively overlay override onto base; override wins on scalars."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged
