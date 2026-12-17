"""Provider factory (comma-separated names build a composite provider)."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from ..config import Config, ticketmaster_key
from ..models import Event
from ..venues import load_venues
from .base import Provider
from .feeds import FeedsProvider
from .fixture import FixtureProvider
from .ticketmaster import TicketmasterProvider

KNOWN_PROVIDERS = ("ticketmaster", "feeds", "fixture")


class CompositeProvider:
    """Query several sources; concatenate their results."""

    def __init__(self, providers: list[Provider]) -> None:
        self.providers = providers
        self.name = "+".join(p.name for p in providers)

    def upcoming(
        self, artist: str, start: datetime, end: datetime, *, kind: str = "music"
    ) -> list[Event]:
        events: list[Event] = []
        for provider in self.providers:
            events.extend(provider.upcoming(artist, start, end, kind=kind))
        return events


def build_provider(
    cfg: Config, *, force_fixture: bool = False, refresh: bool = False
) -> Provider:
    names = ["fixture"] if force_fixture else _provider_names(cfg.provider)
    providers: list[Provider] = []
    for name in names:
        if name == "ticketmaster" and not ticketmaster_key():
            if len(names) == 1:
                raise SystemExit(
                    "Ticketmaster now requires company/partner access, and no key is set.\n"
                    "  - use the venue feeds instead: --provider feeds\n"
                    "  - or export TICKETMASTER_API_KEY=... if you have access"
                )
            print("  provider: skipping ticketmaster (no API key)", file=sys.stderr)
            continue
        providers.append(_build_one(name, cfg, refresh=refresh))
    if not providers:
        raise SystemExit("No usable providers: set TICKETMASTER_API_KEY or configure venues.txt")
    return providers[0] if len(providers) == 1 else CompositeProvider(providers)


def _provider_names(value: str) -> list[str]:
    names = [part.strip() for part in value.split(",") if part.strip()]
    if not names:
        raise SystemExit(f"Empty provider name (expected: {', '.join(KNOWN_PROVIDERS)})")
    unknown = [name for name in names if name not in KNOWN_PROVIDERS]
    if unknown:
        raise SystemExit(
            f"Unknown provider: {', '.join(unknown)} "
            f"(expected: {', '.join(KNOWN_PROVIDERS)})"
        )
    return names


def _build_one(name: str, cfg: Config, *, refresh: bool = False) -> Provider:
    if name == "fixture":
        return FixtureProvider(cfg.fixtures_path, cfg.home.tz)
    if name == "feeds":
        venues = load_venues(cfg.venues_path)
        if not venues:
            raise SystemExit(
                f"No venues found in {cfg.venues_path}.\n"
                "  - copy venues.example.txt to venues.txt (gitignored) and edit\n"
                "  - or use --provider ticketmaster"
            )
        return FeedsProvider(
            venues,
            cfg.home.tz,
            cache_dir=Path(cfg.cache_dir) / "feeds",
            response_ttl=cfg.cache_ttl_seconds,
            refresh=refresh,
            user_agent=cfg.user_agent,
        )
    if name == "ticketmaster":
        key = ticketmaster_key()
        if not key:
            raise SystemExit(
                "Ticketmaster now requires company/partner access and no key is set.\n"
                "  - export TICKETMASTER_API_KEY=...\n"
                "  - or run offline with: python -m concert_discovery --demo"
            )
        return TicketmasterProvider(key)
    raise SystemExit(f"Unknown provider: {name!r}")
