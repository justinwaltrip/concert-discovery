"""Event providers.

A provider answers one question: given a tracked name (musician or comedian),
a kind ("music" or "comedy"), and a date window, return upcoming events.
Implementations should be best-effort; the pipeline re-filters dates/radius
afterwards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ..models import Event


class Provider(Protocol):
    name: str

    def upcoming(
        self, artist: str, start: datetime, end: datetime, *, kind: str = "music"
    ) -> list[Event]:
        ...
