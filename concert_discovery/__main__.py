"""CLI entry point: python -m concert_discovery"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import __version__
from .artists import load_artists, unique_names, upsert_block
from .config import load_config
from .filter import assign_best_artist, select_events
from .musicbrainz import MusicBrainzResolver
from .providers import build_provider
from .render import render_ics, render_markdown
from .sone import SoneClient, SoneError
from .timing import elapsed, format_duration, timed


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="concert-discovery",
        description="Upcoming concerts and comedy near home for hand-curated lists.",
    )
    p.add_argument("--config", default="config.toml", help="config file (default: config.toml)")
    p.add_argument("--artists", help="artist list file (overrides config)")
    p.add_argument("--comedians", help="comedian list file (overrides config)")
    p.add_argument("--out", help="output directory (overrides config)")
    p.add_argument("--venues", help="venue watchlist file (overrides config)")
    p.add_argument(
        "--provider",
        help="concert source(s), comma-separated: ticketmaster, feeds, fixture",
    )
    p.add_argument("--radius", type=float, metavar="KM", help="radius in km")
    p.add_argument("--days", type=int, metavar="N", help="look-ahead window in days")
    p.add_argument("--demo", action="store_true", help="offline fixtures, no API key needed")
    p.add_argument(
        "--refresh",
        action="store_true",
        help="ignore cached feed responses and re-fetch everything",
    )
    p.add_argument(
        "--mbids",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="resolve names via MusicBrainz (default: on for Ticketmaster, off for feeds/demo)",
    )
    p.add_argument("--strict-location", action="store_true", help="drop events with unknown coordinates")
    p.add_argument(
        "--sone-url",
        help="Sone MCP URL, e.g. http://127.0.0.1:5577/<token>/mcp (default: $SONE_MCP_URL)",
    )
    p.add_argument("--sone-token", help="Sone MCP token if not embedded in the URL ($SONE_MCP_TOKEN)")
    p.add_argument(
        "--sone-print",
        action="store_true",
        help="print Tidal favorite artists from Sone and exit",
    )
    p.add_argument(
        "--sync-sone",
        action="store_true",
        help="write Tidal favorites into a managed block in the artist list, then run",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    run_started = time.perf_counter()

    def log_total() -> None:
        print(f"  timing: total: {format_duration(time.perf_counter() - run_started)}", file=sys.stderr)

    args = build_parser().parse_args(argv)

    cfg = load_config(
        args.config,
        radius_km=args.radius,
        window_days=args.days,
        provider=args.provider,
        include_local=not args.demo,
    )
    artists_path = args.artists or cfg.artists_path
    comedians_path = args.comedians or cfg.comedians_path
    if args.venues:
        cfg.venues_path = args.venues
    out_dir = Path(args.out or cfg.out_dir)

    if args.sone_print or args.sync_sone:
        try:
            with timed("sone favorites"):
                favorites = SoneClient(args.sone_url, args.sone_token).favorite_artists()
        except SoneError as exc:
            print(f"Sone: {exc}", file=sys.stderr)
            print(
                "  Enable MCP in Sone settings, then pass --sone-url/--sone-token "
                "or set SONE_MCP_URL/SONE_MCP_TOKEN.",
                file=sys.stderr,
            )
            log_total()
            return 2
        print(f"  Sone: {len(favorites)} favorite artist(s)", file=sys.stderr)
        if args.sone_print:
            for name in favorites:
                print(name)
            if not args.sync_sone:
                return 0
        if args.sync_sone:
            path = Path(artists_path)
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            path.write_text(upsert_block(text, favorites), encoding="utf-8")
            print(f"  wrote {len(favorites)} artist(s) into {path}", file=sys.stderr)

    artists = load_artists(artists_path)
    names = unique_names(artists)

    comedians_file = Path(comedians_path)
    if args.comedians and not comedians_file.exists():
        print(f"Comedians file not found: {comedians_file}", file=sys.stderr)
        log_total()
        return 2
    comedians = load_artists(comedians_file) if comedians_file.exists() else []
    comedian_names = unique_names(comedians)

    if not names and not comedian_names:
        print(f"No artists found in {artists_path} and no comedians in {comedians_path}", file=sys.stderr)
        log_total()
        return 2

    with timed("build provider"):
        provider = build_provider(cfg, force_fixture=args.demo, refresh=args.refresh)
    now = datetime.now(UTC)
    end = now + timedelta(days=cfg.search.window_days)

    # MBIDs only matter for Ticketmaster's keyword search; venue feeds match
    # against the local artist list, so skip the ~1s/artist lookups by default.
    resolve_mbids = args.mbids
    if resolve_mbids is None:
        resolve_mbids = not args.demo and "ticketmaster" in provider.name
    resolver = None
    if resolve_mbids and names:
        resolver = MusicBrainzResolver(
            Path(cfg.cache_dir) / "musicbrainz.json",
            user_agent=cfg.user_agent,
        )
        print(
            f"  resolving {len(names)} artist name(s) via MusicBrainz (~1s each, cached)",
            file=sys.stderr,
        )

    events = []
    for name in names:
        started = time.perf_counter()
        query_name = name
        if resolver:
            resolve_started = time.perf_counter()
            resolved = resolver.resolve(name)
            if resolved:
                query_name = resolved.canonical_name
                print(
                    f"  {name} -> MBID {resolved.mbid} ({resolved.canonical_name}) "
                    f"({elapsed(resolve_started)})",
                    file=sys.stderr,
                )
            else:
                print(
                    f"  {name} -> no MBID match (querying by name) ({elapsed(resolve_started)})",
                    file=sys.stderr,
                )
        found = provider.upcoming(query_name, now, end, kind="music")
        print(
            f"  {name}: {len(found)} raw result(s) ({elapsed(started)})",
            file=sys.stderr,
        )
        events.extend(found)

    events = assign_best_artist(events, names)
    comedy_events = []
    for name in comedian_names:
        started = time.perf_counter()
        found = provider.upcoming(name, now, end, kind="comedy")
        print(
            f"  {name}: {len(found)} raw result(s) (comedy) ({elapsed(started)})",
            file=sys.stderr,
        )
        comedy_events.extend(found)
    events.extend(assign_best_artist(comedy_events, comedian_names))
    with timed("filter events"):
        selected = select_events(
            events,
            cfg.home,
            now=now,
            radius_km=cfg.search.radius_km,
            window_days=cfg.search.window_days,
            strict_location=args.strict_location,
            travel=cfg.travel,
        )

    with timed("write digest + .ics"):
        out_dir.mkdir(parents=True, exist_ok=True)
        digest_path = out_dir / f"digest-{now.astimezone(cfg.home.tz):%Y-%m-%d}.md"
        ics_path = out_dir / "concerts.ics"
        digest_path.write_text(
            render_markdown(selected, cfg, now=now, provider=provider.name), encoding="utf-8"
        )
        ics_path.write_text(render_ics(selected, cfg, now=now), encoding="utf-8")

    reach = f"{cfg.home.label}"
    if cfg.travel:
        reach += " + " + ", ".join(place.label for place in cfg.travel)
    print(
        f"\n{len(selected)} show(s) near {reach} "
        f"in the next {cfg.search.window_days} days.",
        file=sys.stderr,
    )
    print(f"wrote {digest_path}", file=sys.stderr)
    print(f"wrote {ics_path}", file=sys.stderr)
    log_total()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
