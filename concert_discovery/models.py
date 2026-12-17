"""Core data model."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .geo import Point, haversine_km


@dataclass(slots=True)
class Event:
    artist: str
    event_name: str
    start: datetime
    venue: str | None = None
    city: str | None = None
    region: str | None = None
    country: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    url: str | None = None
    source: str = ""
    kind: str = "music"
    time_known: bool = True
    # Set by select_events: nearest qualifying home/travel place.
    near_label: str | None = None
    near_km: float | None = None

    @property
    def location_known(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    def distance_km(self, home: Point) -> float | None:
        if not self.location_known:
            return None
        return haversine_km(home.lat, home.lon, self.latitude, self.longitude)  # type: ignore[arg-type]

    def place(self) -> str:
        parts = [p for p in (self.venue, self.city, self.region) if p]
        if parts:
            return ", ".join(parts)
        return self.country or "unknown venue"
