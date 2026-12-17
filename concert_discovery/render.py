"""Render the digest as Markdown and iCalendar."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from .config import Config
from .models import Event


def _fmt_date(event: Event, cfg: Config) -> str:
    local = event.start.astimezone(cfg.home.tz)
    return local.strftime("%a %d %b %Y")


def _fmt_time(event: Event, cfg: Config) -> str:
    if not event.time_known:
        return "time TBA"
    local = event.start.astimezone(cfg.home.tz)
    return local.strftime("%H:%M")


def render_markdown(
    events: list[Event],
    cfg: Config,
    *,
    now: datetime,
    provider: str,
) -> str:
    end = now + timedelta(days=cfg.search.window_days)
    lines: list[str] = []
    lines.append(f"# Concerts near {cfg.home.label}")
    lines.append("")
    reach = f" · within {cfg.search.radius_km:g} km"
    if cfg.travel:
        reach += " (home) or " + ", ".join(
            f"{place.label} ({place.radius_km or cfg.search.radius_km:g} km)"
            for place in cfg.travel
        )
    lines.append(
        f"_{now.astimezone(cfg.home.tz):%Y-%m-%d} → {end.astimezone(cfg.home.tz):%Y-%m-%d}"
        f"{reach} · source: {provider}_"
    )
    lines.append("")

    if not events:
        lines.append(
            "No upcoming shows found for your artists or comedians in this window/radius."
        )
        lines.append("")
        return "\n".join(lines)

    current_day = None
    for event in events:
        day = _fmt_date(event, cfg)
        if day != current_day:
            lines.append(f"## {day}")
            lines.append("")
            current_day = day

        if event.near_km is None:
            distance = event.distance_km(cfg.home.point)
            dist = "distance unknown" if distance is None else f"{distance:.0f} km"
        elif event.near_label and event.near_label != cfg.home.label:
            dist = f"{event.near_km:.0f} km from {event.near_label}"
        else:
            dist = f"{event.near_km:.0f} km"

        title = f"**{event.artist}**"
        if event.kind == "comedy":
            title += " (comedy)"
        if event.event_name and event.event_name.casefold() != event.artist.casefold():
            title += f" — {event.event_name}"
        detail = f"{_fmt_time(event, cfg)} · {event.place()} · {dist}"
        line = f"- {title}  \n  {detail}"
        if event.url:
            line += f" · [tickets]({event.url})"
        lines.append(line)
        lines.append("")

    lines.append("")
    lines.append(f"_{len(events)} show(s) found._")
    lines.append("")
    return "\n".join(lines)


def render_ics(events: list[Event], cfg: Config, *, now: datetime) -> str:
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//concert-discovery//POC//EN",
        "CALSCALE:GREGORIAN",
    ]
    for event in events:
        start = event.start.astimezone(UTC)
        end = start + timedelta(hours=2)
        uid = hashlib.sha1(
            f"{event.artist}|{event.start.isoformat()}|{event.venue}".encode()
        ).hexdigest()
        desc = event.url or event.event_name
        if event.time_known:
            dtstart = f"DTSTART:{start:%Y%m%dT%H%M%SZ}"
            dtend = f"DTEND:{end:%Y%m%dT%H%M%SZ}"
        else:
            # Date-only sources: emit an all-day event rather than a made-up time.
            local_day = event.start.astimezone(cfg.home.tz)
            dtstart = f"DTSTART;VALUE=DATE:{local_day:%Y%m%d}"
            dtend = f"DTEND;VALUE=DATE:{local_day + timedelta(days=1):%Y%m%d}"
        out.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}@concert-discovery",
                f"DTSTAMP:{stamp}",
                dtstart,
                dtend,
                f"SUMMARY:{_ics_escape(event.artist)}",
                f"LOCATION:{_ics_escape(event.place())}",
                f"DESCRIPTION:{_ics_escape(desc)}",
            ]
        )
        if event.kind == "comedy":
            out.append("CATEGORIES:Comedy")
        if event.url:
            out.append(f"URL:{_ics_escape(event.url)}")
        out.append("END:VEVENT")
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )
