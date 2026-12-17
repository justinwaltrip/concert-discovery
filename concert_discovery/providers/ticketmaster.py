"""Ticketmaster Discovery API provider.

Free key required (non-commercial): https://developer.ticketmaster.com/
Set TICKETMASTER_API_KEY in the environment.

Docs: https://developer.ticketmaster.com/products-and-docs/apis/discovery-api/v2/
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..http import HTTPError, get_json, make_limiter
from ..matching import is_tribute, names_match
from ..models import Event

BASE = "https://app.ticketmaster.com/discovery/v2/events.json"


class TicketmasterProvider:
    name = "ticketmaster"

    def __init__(self, api_key: str, *, size: int = 50, min_interval: float = 0.25) -> None:
        if not api_key:
            raise ValueError("Ticketmaster provider needs an API key")
        self.api_key = api_key
        self.size = size
        self._limiter = make_limiter(min_interval)

    def upcoming(
        self, artist: str, start: datetime, end: datetime, *, kind: str = "music"
    ) -> list[Event]:
        params = {
            "apikey": self.api_key,
            "keyword": artist,
            "classificationName": "comedy" if kind == "comedy" else "music",
            "startDateTime": _tm_time(start),
            "endDateTime": _tm_time(end),
            "size": self.size,
            "sort": "date,asc",
            "locale": "*",
        }
        try:
            data = get_json(BASE, params, limiter=self._limiter)
        except HTTPError as exc:
            if exc.status in (401, 403):
                raise HTTPError(
                    exc.status,
                    exc.url,
                    "Ticketmaster rejected the key (401/403). Check TICKETMASTER_API_KEY.",
                ) from exc
            if exc.status == 429:
                raise HTTPError(exc.status, exc.url, "Ticketmaster rate limit hit (429).") from exc
            raise
        return parse_events(data, artist, kind=kind)


def _tm_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_events(data: Any, artist: str, *, kind: str = "music") -> list[Event]:
    events: list[Event] = []
    raw_events = (data or {}).get("_embedded", {}).get("events", [])
    for raw in raw_events:
        parsed = _parse_event(raw, artist, kind)
        if parsed is not None:
            events.append(parsed)
    return events


def _parse_event(raw: dict, artist: str, kind: str = "music") -> Event | None:
    name = raw.get("name", "")
    if is_tribute(name):
        return None
    attractions = (raw.get("_embedded") or {}).get("attractions") or []
    names = [a.get("name", "") for a in attractions]
    # Ticketmaster keyword search can return co-billed or unrelated shows.
    if (
        names
        and not any(names_match(artist, n) for n in names)
        and not names_match(artist, raw.get("name", ""))
    ):
        return None

    start = _parse_start(raw.get("dates") or {})
    if start is None:
        return None

    venues = (raw.get("_embedded") or {}).get("venues") or []
    venue = venues[0] if venues else {}
    location = venue.get("location") or {}
    city = (venue.get("city") or {}).get("name")
    region = (venue.get("state") or {}).get("name")
    country = (venue.get("country") or {}).get("name")

    return Event(
        artist=artist,
        event_name=raw.get("name", artist),
        start=start,
        venue=venue.get("name"),
        city=city,
        region=region,
        country=country,
        latitude=_to_float(location.get("latitude")),
        longitude=_to_float(location.get("longitude")),
        url=raw.get("url"),
        source="ticketmaster",
        kind=kind,
    )


def _parse_start(dates: dict) -> datetime | None:
    start = dates.get("start") or {}
    dt = start.get("dateTime")
    if dt:
        try:
            return datetime.fromisoformat(dt)
        except ValueError:
            pass
    date_only = start.get("localDate")
    if date_only:
        try:
            return datetime.fromisoformat(date_only).replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
