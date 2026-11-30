"""Window + radius filtering, artist assignment, dedupe, and ordering."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from .config import Home, Place
from .matching import best_artist
from .models import Event


def select_events(
    events: list[Event],
    home: Home,
    *,
    now: datetime,
    radius_km: float,
    window_days: int,
    strict_location: bool = False,
    travel: Iterable[Place] = (),
) -> list[Event]:
    """Keep events in the window and within reach of home or a travel city.

    An event is kept when it is inside the radius of *any* place. Each kept
    event records the closest qualifying place so the digest can say
    "90 km from Philadelphia".
    """
    horizon = now + timedelta(days=window_days)
    places = _places(home, radius_km, travel)
    kept: dict[tuple[str, str, str], Event] = {}

    for event in events:
        start = event.start
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        if start < now or start > horizon:
            continue

        nearest = _nearest_place(event, places)
        if event.location_known:
            if nearest is None:
                continue
            event.near_km, event.near_label = nearest
        elif strict_location:
            continue

        key = (
            event.artist.casefold(),
            start.date().isoformat(),
            (event.venue or event.city or "").casefold(),
        )
        kept.setdefault(key, event)

    return sorted(kept.values(), key=lambda e: (e.start, e.artist.casefold()))


def assign_best_artist(events: list[Event], names: Iterable[str]) -> list[Event]:
    """Relabel each event with its single best tracked artist.

    Venue feeds emit the same show once per matching artist ("Lawrence" and
    "Donald Lawrence"); this collapses those to the best match.
    """
    names = list(names)
    for event in events:
        match = best_artist(event.event_name or event.artist, names)
        if match is not None:
            event.artist = match[0]
    return events


def _places(
    home: Home, radius_km: float, travel: Iterable[Place]
) -> list[tuple[Place, float]]:
    places = [(home, home.radius_km if home.radius_km is not None else radius_km)]
    for place in travel:
        limit = place.radius_km if place.radius_km is not None else radius_km
        places.append((place, limit))
    return places


def _nearest_place(
    event: Event, places: list[tuple[Place, float]]
) -> tuple[float, str] | None:
    nearest: tuple[float, str] | None = None
    for place, limit in places:
        distance = event.distance_km(place.point)
        if distance is None or distance > limit:
            continue
        if nearest is None or distance < nearest[0]:
            nearest = (distance, place.label)
    return nearest
