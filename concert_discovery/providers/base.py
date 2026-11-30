"""Concert providers.

A provider answers one question: given an artist name and a date window,
return upcoming events. Implementations should be best-effort; the pipeline
re-filters dates/radius afterwards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ..models import Event


class Provider(Protocol):
    name: str

    def upcoming(self, artist: str, start: datetime, end: datetime) -> list[Event]:
        ...
