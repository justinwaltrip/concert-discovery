"""Window + radius filtering, dedupe, and ordering."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .config import Home
from .models import Event


def select_events(
    events: list[Event],
    home: Home,
    *,
    now: datetime,
    radius_km: float,
    window_days: int,
    strict_location: bool = False,
) -> list[Event]:
    horizon = now + timedelta(days=window_days)
    kept: dict[tuple[str, str, str], Event] = {}

    for event in events:
        start = event.start
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        if start < now or start > horizon:
            continue

        distance = event.distance_km(home.point)
        if distance is None:
            if strict_location:
                continue
        elif distance > radius_km:
            continue

        key = (
            event.artist.casefold(),
            start.date().isoformat(),
            (event.venue or event.city or "").casefold(),
        )
        kept.setdefault(key, event)

    return sorted(kept.values(), key=lambda e: (e.start, e.artist.casefold()))
