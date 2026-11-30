"""Provider factory."""

from __future__ import annotations

from ..config import Config, ticketmaster_key
from .base import Provider
from .fixture import FixtureProvider
from .ticketmaster import TicketmasterProvider


def build_provider(cfg: Config, *, force_fixture: bool = False) -> Provider:
    name = "fixture" if force_fixture else cfg.provider
    if name == "fixture":
        return FixtureProvider(cfg.fixtures_path, cfg.home.tz)
    if name == "ticketmaster":
        key = ticketmaster_key()
        if not key:
            raise SystemExit(
                "No Ticketmaster API key found.\n"
                "  - get a free key at https://developer.ticketmaster.com/\n"
                "  - export TICKETMASTER_API_KEY=...\n"
                "  - or run offline with: python -m concert_discovery --demo"
            )
        return TicketmasterProvider(key)
    raise SystemExit(f"Unknown provider: {name!r} (expected: ticketmaster, fixture)")
