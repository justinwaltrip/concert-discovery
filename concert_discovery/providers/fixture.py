"""Offline fixture provider used by `--demo` and tests.

Fixture entries are relative to "today" so the demo never goes stale:

    {
      "artist": "Phoebe Bridgers",
      "event_name": "Phoebe Bridgers",
      "offset_days": 6,
      "time": "20:00",
      "venue": "Brooklyn Steel",
      "city": "Brooklyn",
      "region": "NY",
      "country": "United States",
      "lat": 40.7195,
      "lon": -73.9474,
      "url": "https://example.com/..."
    }

Entries with ``"kind": "comedy"`` mirror comedy venue shows: they are matched
against the curated comedians list instead of the music artists list.
"""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta, tzinfo
from pathlib import Path

from ..matching import names_match
from ..models import Event


class FixtureProvider:
    name = "fixture"

    def __init__(self, path: str | Path, tz: tzinfo, *, today: datetime | None = None) -> None:
        path = Path(path)
        self._raw = json.loads(path.read_text(encoding="utf-8"))
        # Optional gitignored sibling (e.g. events.local.json) for personal data.
        local = path.with_name(f"{path.stem}.local{path.suffix}")
        if local.exists():
            self._raw += json.loads(local.read_text(encoding="utf-8"))
        self._tz = tz
        base = today or datetime.now(tz)
        self._today = base.date()

    def upcoming(
        self, artist: str, start: datetime, end: datetime, *, kind: str = "music"
    ) -> list[Event]:
        events: list[Event] = []
        for item in self._raw:
            if _kind(item) != kind:
                continue
            if not names_match(artist, item.get("artist", "")):
                continue
            events.append(self._event(item, artist, kind))
        return events

    def _event(self, item: dict, artist: str, kind: str) -> Event:
        try:
            hh, mm = (int(x) for x in item.get("time", "20:00").split(":"))
        except ValueError:
            hh, mm = 20, 0
        day = self._today + timedelta(days=int(item.get("offset_days", 0)))
        when = datetime.combine(day, time(hh, mm), tzinfo=self._tz)
        return Event(
            artist=artist,
            event_name=item.get("event_name", artist),
            start=when,
            venue=item.get("venue"),
            city=item.get("city"),
            region=item.get("region"),
            country=item.get("country"),
            latitude=item.get("lat"),
            longitude=item.get("lon"),
            url=item.get("url"),
            source=self.name,
            kind=kind,
        )


def _kind(item: dict) -> str:
    return str(item.get("kind") or "music")
