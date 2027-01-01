"""Venue/promoter calendar provider.

Ticketmaster misses Etix/AXS shows (and is now company/partner-gated), so this
provider reads venue calendars directly. It pulls each calendar once per run
and matches line-ups locally against the tracked artist list.

Supported site shapes (verified 2026-12-04):

- ``wp-posts``      — WordPress REST posts, title ``Artist ∙ Date``.
- ``promowest``     — PromoWest JSON API, ``headline`` + ``date``/``time_show``
  (rooms across the PromoWest/AXS network).
- ``jsonld-listing``— a listing page linking to event pages, each with
  ``schema.org`` JSON-LD. Follows ``/page/N/`` pagination; point it at the full
  list, not a 20-event homepage widget.
- ``jsonld-sitemap``— an XML sitemap listing event pages with JSON-LD. Pages
  are cached so repeat runs are cheap.
- ``mrsmalls``     — WordPress microdata on the per-room listing pages.
- ``tribe``        — The Events Calendar REST API, ``/wp-json/tribe/events/v1/events``.
- ``squarespace``  — Squarespace collection JSON, ``<collection>?format=json``.
- ``jsonld-rendered`` — like ``jsonld-listing`` but the listing page (and any
  event pages that don't serve JSON-LD directly) is rendered in headless
  Chrome first. For JS-only sites and Cloudflare/Vercel bot challenges.
- ``calendar-rendered`` — renders a calendar of ``<a title="Artist - Ddd,
  Month DD, YYYY">`` cards, one pass per page. For sites whose listing already
  carries the date but whose event pages are protected.
- ``capa``        — a Tessitura WordPress productions REST endpoint; the
  performance date and room are read from the rendered body.
- ``nfl-events``  — an NFL club event calendar (stadium concerts), where each
  card carries a date, detail link, and room.
- ``opendate``    — an Opendate public venue listing (often embedded in a
  Wix/Eventbrite venue site): event cards carry title, date, show time, and
  ticket link; follows ``rel="next"`` pagination.
- ``rss``         — an RSS/Event feed (Carbonhouse ``ev:startdate``, a
  Culture/Tessitura-style ``<datetime>``/``<date>`` + ``<venue>``, or an
  Events Manager feed whose ``<pubDate>`` is the event start).
- ``rss-rendered``— the same feed fetched through headless Chrome when the
  host blocks plain HTTP with a WAF.
- ``livenation``  — a Live Nation venue page (events embedded in the
  Next.js payload; includes Ticketmaster-hosted shows).
- ``webflow-calendar`` — a Webflow listing whose embedded FullCalendar cards
  carry ``.title`` / ``.start-date`` / event link (e.g. Beachland).
- ``html-table``  — a simple HTML table of dated rows (date cell + title cell).
- ``embedded-ical`` — event detail pages containing ``data:text/calendar``
  ``VEVENT`` links (Rivers Casino).
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from datetime import time as dtime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from ..http import HTTPError, get_json, get_text, make_limiter
from ..matching import is_tribute, normalize
from ..models import Event
from ..timing import elapsed
from ..venues import Venue

GetJson = Callable[[str, dict[str, Any] | None], Any]
GetText = Callable[[str], str]

_TITLE_SEP = re.compile(r"\s*[∙•·]\s*")
_TIME_FORMATS = ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y")
_OPENDATE_CARD = re.compile(r"class=['\"][^'\"]*\bconfirm-card\b[^'\"]*['\"]")
_OPENDATE_TITLE = re.compile(
    r"<a\b[^>]*\bhref=[\"']([^\"']+)[\"'][^>]*>\s*<strong\b[^>]*>(.*?)</strong>",
    re.DOTALL | re.IGNORECASE,
)
_OPENDATE_DATE = re.compile(
    r"<p\b[^>]*\bpublic-listing-date\b[^>]*>(.*?)</p>", re.DOTALL | re.IGNORECASE
)
_OPENDATE_SHOW_TIME = re.compile(r"\bShow:\s*(\d{1,2}:\d{2}\s*[AP]M)", re.IGNORECASE)
_OPENDATE_REL_NEXT = re.compile(r"\brel=[\"']next[\"']", re.IGNORECASE)
_LD_JSON = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE
)
_HREF = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
_EVENT_PATH = re.compile(r"/(?:events?|shows?|calendar)/[^/]+", re.IGNORECASE)
_NON_EVENT_PATH = re.compile(r"/(?:page/\d+|feed)(?:/|$)", re.IGNORECASE)
_PAGE_LINK = re.compile(r'href=["\']([^"\']*/page/\d+/?)(?:[?#][^"\']*)?["\']', re.IGNORECASE)
_DATE_IN_PATH = re.compile(r"/(\d{4})/(\d{1,2})/(\d{1,2})/")
_SITEMAP_RECENT_DAYS = 400
_CACHE_TTL_SECONDS = 7 * 24 * 3600
_RESPONSE_TTL_SECONDS = 60 * 60
_CACHE_VERSION = 1
_RESPONSE_CACHE_VERSION = 1
_MRSMALLS_ROOMS = ("theatre", "funhouse", "cafe", "sanctuary", "offiste")
_BROWSER_TIMEOUT_SECONDS = 90
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# Hosts that host event pages but hide the real lineup behind a gated API; never
# follow these when a rendered listing links off-site.
_BLOCKED_EVENT_HOSTS = (
    "ticketmaster.com",
    "ticketmaster.ca",
    "axs.com",
    "livenation.com",
    "etix.com",
    "ticketweb.com",
    "stubhub.com",
    "seatgeek.com",
)
_A_TAG = re.compile(r"<a\b[^>]*>", re.IGNORECASE)
_ATTR_HREF = re.compile(r'\bhref=["\']([^"\']+)["\']', re.IGNORECASE)
_ATTR_TITLE = re.compile(r'\btitle=["\'](.*?)["\']', re.IGNORECASE | re.DOTALL)
_DATED_TITLE = re.compile(
    r"^(?P<name>.+?)\s+[-\u2013\u2014]\s+"
    r"(?P<day>[A-Z][a-z]+,\s+[A-Z][a-z]+\s+\d{1,2},\s+\d{4})$"
)
_DATED_TITLE_FORMATS = ("%A, %B %d, %Y", "%a, %B %d, %Y")
_LN_DATE = re.compile(r'\\"start_date_local\\":\\"(\d{4}-\d{2}-\d{2})\\"')
_LN_TIME = re.compile(r'\\"start_time_local\\":\\"(\d{2}:\d{2}:\d{2})\\"')
_LN_NAME = re.compile(r'\\"name\\":\\"((?:[^"\\]|\\.)*?)\\"')
_LN_URL = re.compile(r'\\"url\\":\\"((?:[^"\\]|\\.)*?)\\"')
_LN_SKIP = re.compile(
    r"\b(?:parking|lawn pass|waitlist|premium season|vinyl room|not a concert ticket)\b",
    re.IGNORECASE,
)
_WEBFLOW_CARD = re.compile(
    r'<div[^>]*\bclass=["\'][^"\']*\bec-col-item\b[^"\']*["\'][^>]*>.*?'
    r'<div\s+class=["\']title["\']>\s*<div>(.*?)</div>.*?'
    r'<div\s+class=["\']start-date["\']>\s*<div>(.*?)</div>.*?'
    r'<a[^>]*href=["\']([^"\']+)["\']',
    re.DOTALL | re.IGNORECASE,
)
_TABLE_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
_TABLE_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.DOTALL | re.IGNORECASE)
_DATA_ICAL_HREF = re.compile(
    r'href=["\'](data:text/calendar[^"\']+)["\']', re.IGNORECASE
)
_TABLE_DATE_FORMATS = ("%A, %B %d, %Y", "%B %d, %Y", "%a, %b %d, %Y")


class BrowserError(RuntimeError):
    """Headless browser could not be found or failed to render a page."""
_MS_EVENT = re.compile(
    r'itemprop="startDate"[^>]*content="([^"]+)".*?'
    r'href="(https://mrsmalls\.com/events/[^"]+)".*?'
    r'itemprop="name"[^>]*>\s*(.*?)\s*</h[1-6]>',
    re.DOTALL | re.IGNORECASE,
)
# Tessitura WordPress productions keep the performance date in the rendered
# body, e.g. "Thursday, May 6, 2027 | 7:00 PM".
_CAPA_DATE = re.compile(
    r"(?P<weekday>[A-Z][a-z]+),\s+(?P<month>[A-Z][a-z]+)\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})"
    r"(?:\s*\|\s*(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*(?P<ampm>[APap][Mm]))?"
)
_CAPA_ROOM = re.compile(r"<h3[^>]*>\s*(.*?)\s*</h3>", re.IGNORECASE | re.DOTALL)
_CAPA_VENUE_WORDS = (
    "theatre",
    "theater",
    "hall",
    "center",
    "centre",
    "pavilion",
    "auditorium",
    "arena",
    "stage",
)
# NFL club event calendars render cards with a date, a detail link, and the
# room. The card title is often a news headline, so the detail page's <title>
# is used for the line-up.
_NFL_CARD = re.compile(
    r'nfl-o-event-card__date">\s*(?P<date>[^<]+?)\s*</p>.*?'
    r'nfl-o-event-card__title">\s*<a[^>]+href="(?P<link>[^"]+)"[^>]*>(?P<title>.*?)</a>.*?'
    r'(?:nfl-o-event-card__summary">(?P<summary>.*?)</div>.*?)?'
    r'nfl-o-event-card__location">\s*(?P<location>[^<]*?)\s*</p>',
    re.DOTALL | re.IGNORECASE,
)
_SUPPORT_KEYWORD = re.compile(
    r"\bwith\s+(?:special\s+guests?|support(?:\s+acts?)?|guests?)\s+([^.!;\n]{2,120})",
    re.IGNORECASE,
)
_SUPPORT_CAPITAL = re.compile(r"\bWith\s+([A-Z][^.!;\n]{2,120})")
# e.g. "Sat Jun 12 | 06:00 PM - 11:00 PM" (the year is omitted).
_NFL_DATE = re.compile(
    r"(?P<weekday>[A-Z][a-z]{2})\s+(?P<month>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})"
    r"(?:\s*\|\s*(?P<time>\d{1,2}:\d{2}\s*[AP]M))?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Show:
    title: str
    start: datetime
    venue: Venue
    url: str | None = None
    time_known: bool = True


def _find_browser() -> str | None:
    override = os.environ.get("CONCERT_DISCOVERY_BROWSER")
    if override:
        return override
    candidates = (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "google-chrome",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
    )
    for candidate in candidates:
        if Path(candidate).exists() or shutil.which(candidate):
            return candidate
    return None


def browser_render(url: str, *, timeout: float = _BROWSER_TIMEOUT_SECONDS) -> str:
    """Render ``url`` in headless Chrome and return the post-JS DOM."""
    exe = _find_browser()
    if exe is None:
        raise BrowserError(
            "no headless browser found; set CONCERT_DISCOVERY_BROWSER to a "
            "Chrome/Chromium binary"
        )
    with tempfile.TemporaryDirectory(prefix="concert-discovery-chrome-") as profile:
        cmd = [
            exe,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            f"--user-agent={_BROWSER_USER_AGENT}",
            f"--user-data-dir={profile}",
            "--virtual-time-budget=45000",
            "--run-all-compositor-stages-before-draw",
            "--dump-dom",
            url,
        ]
        try:
            proc = subprocess.run(
                cmd, check=False, capture_output=True, text=True, timeout=timeout
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BrowserError(f"browser render failed for {url}: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = (proc.stderr or "").strip().splitlines()
        detail = detail[-1] if detail else f"exit {proc.returncode}"
        raise BrowserError(f"browser render failed for {url}: {detail}")
    return proc.stdout


class FeedsProvider:
    name = "feeds"

    def __init__(
        self,
        venues: list[Venue],
        tz: tzinfo,
        *,
        get: GetJson | None = None,
        fetch_text: GetText | None = None,
        render: GetText | None = None,
        cache_dir: str | Path | None = None,
        response_ttl: float = _RESPONSE_TTL_SECONDS,
        refresh: bool = False,
        user_agent: str = "concert-discovery-poc/0.1",
        min_interval: float = 0.25,
        max_pages: int = 300,
        workers: int = 5,
        now: datetime | None = None,
    ) -> None:
        self.venues = venues
        limiter = make_limiter(min_interval)
        headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self._ctx = _Context(
            tz=tz,
            now=now or datetime.now(tz),
            get_json=get
            or (lambda url, params: get_json(url, params, headers=headers, limiter=limiter)),
            get_text=fetch_text
            or (
                lambda url: get_text(
                    url, headers={"User-Agent": user_agent}, limiter=limiter
                )
            ),
            render=render or browser_render,
            cache=_Cache(
                cache_dir,
                response_ttl=response_ttl,
                refresh=refresh,
            ),
            max_pages=max_pages,
            workers=workers,
        )
        self._shows: list[Show] | None = None
        # (show, normalized title, is-tribute) built once in _load(): upcoming()
        # runs once per tracked name (~170), so re-normalizing every show
        # title on every call dominated cached runs.
        self._index: list[tuple[Show, str, bool]] | None = None

    def upcoming(
        self, artist: str, start: datetime, end: datetime, *, kind: str = "music"
    ) -> list[Event]:
        if self._index is None:
            self._load()
        assert self._index is not None
        wanted = normalize(artist)
        if not wanted:
            return []
        events: list[Event] = []
        for show, title_norm, tribute in self._index:
            # Music artists only match music rooms; comedians match comedy
            # rooms and theaters/music rooms that book touring comics.
            if kind == "music" and show.venue.kind != "music":
                continue
            if show.start < start or show.start > end:
                continue
            if tribute or not title_norm:
                continue
            # Same rule as matching.match_rank, on precomputed forms.
            if wanted != title_norm and not (
                len(wanted) >= 5
                and len(title_norm) >= 5
                and (
                    f" {wanted} " in f" {title_norm} "
                    or f" {title_norm} " in f" {wanted} "
                )
            ):
                continue
            events.append(
                Event(
                    artist=artist,
                    event_name=show.title,
                    start=show.start,
                    venue=show.venue.name,
                    time_known=show.time_known,
                    latitude=show.venue.latitude,
                    longitude=show.venue.longitude,
                    url=show.url,
                    source=self.name,
                    kind=kind,
                )
            )
        return events

    def _load(self) -> list[Show]:
        if self._shows is not None:
            return self._shows
        started = time.perf_counter()
        shows: list[Show] = []
        for venue in self.venues:
            adapter = _ADAPTERS.get(venue.adapter)
            if adapter is None:
                print(f"  feeds: unknown adapter {venue.adapter!r} for {venue.name}", file=sys.stderr)
                continue
            venue_started = time.perf_counter()
            try:
                found = adapter(venue, self._ctx)
                shows.extend(found)
                print(
                    f"  feeds: {venue.name}: {len(found)} event(s) ({elapsed(venue_started)})",
                    file=sys.stderr,
                )
            except HTTPError as exc:
                print(
                    f"  feeds: {venue.name}: HTTP {exc.status} ({elapsed(venue_started)})",
                    file=sys.stderr,
                )
            except (ValueError, KeyError, TypeError, ET.ParseError) as exc:
                print(
                    f"  feeds: {venue.name}: bad payload ({exc}) ({elapsed(venue_started)})",
                    file=sys.stderr,
                )
            except OSError as exc:
                # Slow/refused connections (timeouts are OSError) must not
                # abort the whole run.
                print(
                    f"  feeds: {venue.name}: network error ({exc}) ({elapsed(venue_started)})",
                    file=sys.stderr,
                )
            except BrowserError as exc:
                print(
                    f"  feeds: {venue.name}: {exc} ({elapsed(venue_started)})",
                    file=sys.stderr,
                )
        self._shows = _dedupe(shows)
        self._index = [(show, normalize(show.title), is_tribute(show.title)) for show in self._shows]
        print(
            f"  feeds: loaded {len(self._shows)} unique show(s) "
            f"from {len(self.venues)} venue(s) ({elapsed(started)})",
            file=sys.stderr,
        )
        return self._shows


@dataclass(slots=True)
class _Context:
    tz: tzinfo
    now: datetime
    get_json: GetJson
    get_text: GetText
    render: GetText
    cache: _Cache
    max_pages: int
    workers: int

    def fetch_text(self, url: str) -> str:
        cached = self.cache.get_response(url, "text")
        if cached is not None:
            return cached
        text = self.get_text(url)
        self.cache.set_response(url, "text", text)
        return text

    def fetch_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        key = _cache_key(url, params)
        cached = self.cache.get_response(key, "json")
        if cached is not None:
            return cached
        data = self.get_json(url, params)
        self.cache.set_response(key, "json", data)
        return data

    def render_html(self, url: str) -> str:
        cached = self.cache.get_response(url, "render")
        if cached is not None:
            return cached
        text = self.render(url)
        self.cache.set_response(url, "render", text)
        return text

    def shows_for_pages(self, venue: Venue, urls: Iterable[str]) -> list[Show]:
        pages = list(dict.fromkeys(urls))[: self.max_pages]
        if not pages:
            return []
        shows: list[Show] = []
        if len(pages) == 1 or self.workers <= 1:
            for url in pages:
                shows.extend(self._safe_page(url, venue))
            return shows
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for found in pool.map(lambda url: self._safe_page(url, venue), pages):
                shows.extend(found)
        return shows

    def _safe_page(self, url: str, venue: Venue) -> list[Show]:
        # A retired show can linger in a sitemap and 404; skip it rather than
        # dropping every other show at the venue.
        try:
            return self.shows_from_page(url, venue)
        except HTTPError as exc:
            print(f"  feeds: {venue.name}: skipping {url} ({exc})", file=sys.stderr)
            return []

    def shows_from_page(self, url: str, venue: Venue) -> list[Show]:
        nodes = self.cache.get(url)
        if nodes is None:
            try:
                nodes = _jsonld_nodes(self.fetch_text(url))
            except HTTPError as exc:
                if exc.status == 404:
                    # Retired event pages linger in sitemaps; cache the empty
                    # result so cached runs don't re-fetch the 404.
                    self.cache.set(url, [])
                    return []
                raise
            self.cache.set(url, nodes)
        shows = []
        for node in nodes:
            show = _show_from_node(node, venue, self.tz)
            if show is not None:
                shows.append(show)
        return shows


class _Cache:
    """On-disk cache of parsed JSON-LD nodes and raw fetched responses.

    Parsed event pages change rarely, so they live for a week. Raw listing,
    sitemap, JSON and rendered responses are reused for a shorter window so a
    quick re-run skips the slow fetches without hiding newly posted shows.
    """

    def __init__(
        self,
        root: str | Path | None,
        ttl: float = _CACHE_TTL_SECONDS,
        *,
        response_ttl: float = _RESPONSE_TTL_SECONDS,
        refresh: bool = False,
    ) -> None:
        self.root = Path(root) if root else None
        self.ttl = ttl
        self.response_ttl = response_ttl
        self.refresh = refresh

    def _path(self, url: str, suffix: str = "") -> Path:
        assert self.root is not None
        return self.root / f"{hashlib.sha1(url.encode()).hexdigest()}{suffix}.json"

    def get(self, url: str) -> list[dict] | None:
        if self.root is None or self.refresh:
            return None
        data = self._load(self._path(url))
        if not data or data.get("version") != _CACHE_VERSION or data.get("url") != url:
            return None
        if time.time() - float(data.get("fetched", 0)) > self.ttl:
            return None
        nodes = data.get("nodes")
        return nodes if isinstance(nodes, list) else None

    def has(self, url: str) -> bool:
        return self.get(url) is not None

    def set(self, url: str, nodes: list[dict]) -> None:
        if self.root is None:
            return
        self._write(
            self._path(url),
            {"version": _CACHE_VERSION, "url": url, "fetched": time.time(), "nodes": nodes},
        )

    def get_response(self, url: str, kind: str) -> Any:
        if self.root is None or self.refresh:
            return None
        data = self._load(self._path(url, f".{kind}"))
        if not data or data.get("version") != _RESPONSE_CACHE_VERSION:
            return None
        if data.get("url") != url or data.get("kind") != kind:
            return None
        if time.time() - float(data.get("fetched", 0)) > self.response_ttl:
            return None
        return data.get("body")

    def set_response(self, url: str, kind: str, body: Any) -> None:
        if self.root is None:
            return
        self._write(
            self._path(url, f".{kind}"),
            {
                "version": _RESPONSE_CACHE_VERSION,
                "url": url,
                "kind": kind,
                "fetched": time.time(),
                "body": body,
            },
        )

    @staticmethod
    def _load(path: Path) -> dict | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write(self, path: Path, payload: dict) -> None:
        if self.root is None:
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass


def _cache_key(url: str, params: dict[str, Any] | None) -> str:
    if not params:
        return url
    return f"{url}?{urllib.parse.urlencode(sorted(params.items()))}"


def _wp_posts(venue: Venue, ctx: _Context) -> list[Show]:
    base = venue.url.rstrip("/") + "/wp-json/wp/v2/posts"
    shows: list[Show] = []
    for page in range(1, 6):
        payload = ctx.fetch_json(
            base,
            {
                "per_page": 100,
                "page": page,
                "orderby": "date",
                "order": "asc",
                "_fields": "title,date,link",
            },
        )
        if not isinstance(payload, list) or not payload:
            break
        for post in payload:
            title = html.unescape((post.get("title") or {}).get("rendered") or "").strip()
            parsed = parse_wp_title(title, ctx.tz)
            if parsed is None:
                continue
            name, start = parsed
            # WP titles carry a date only; keep 20:00 for sorting/windowing
            # but mark the time as TBA in the digest and .ics.
            shows.append(Show(name, start, venue, post.get("link"), time_known=False))
        if len(payload) < 100:
            break
    return shows


def parse_wp_title(title: str, tz: tzinfo) -> tuple[str, datetime] | None:
    """Parse ``Artist  ∙  February 20, 2027`` into (artist, local start)."""
    parts = _TITLE_SEP.split(title)
    if len(parts) < 2:
        return None
    name = parts[0].strip()
    day = _parse_day(parts[-1].strip(), tz)
    if not name or day is None:
        return None
    return name, day


def _promowest(venue: Venue, ctx: _Context) -> list[Show]:
    base, params = _split_url(venue.url)
    shows: list[Show] = []
    for page in range(1, 21):
        payload = ctx.fetch_json(base, {**params, "page": page})
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not data:
            break
        for item in data:
            if item.get("date_tbd"):
                continue
            title = (item.get("headline") or item.get("composed_headline") or "").strip()
            start = _parse_promowest_start(item, ctx.tz)
            if not title or start is None:
                continue
            shows.append(
                Show(title, start, venue, item.get("tickets_url") or item.get("url"))
            )
        per_page = int(payload.get("per_page", 15) or 15) if isinstance(payload, dict) else 15
        if len(data) < per_page:
            break
    return shows


def _tribe(venue: Venue, ctx: _Context) -> list[Show]:
    base, params = _split_url(venue.url)
    params.setdefault("per_page", "100")
    shows: list[Show] = []
    for page in range(1, 21):
        payload = ctx.fetch_json(base, {**params, "page": page})
        items = payload.get("events") if isinstance(payload, dict) else payload
        if not items:
            break
        for item in items:
            title = html.unescape(str(item.get("title") or "")).strip()
            start, time_known = _parse_tribe_start(item, ctx.tz)
            if not title or start is None:
                continue
            shows.append(
                Show(
                    _clean_title(title, venue),
                    start,
                    venue,
                    item.get("url"),
                    time_known=time_known,
                )
            )
        total_pages = int(payload.get("total_pages") or page) if isinstance(payload, dict) else page
        if page >= total_pages:
            break
    return shows


def _squarespace(venue: Venue, ctx: _Context) -> list[Show]:
    base, params = _split_url(venue.url)
    payload = ctx.fetch_json(base, {**params, "format": "json"})
    items = []
    if isinstance(payload, dict):
        items = payload.get("upcoming") or payload.get("items") or []
    shows: list[Show] = []
    for item in items:
        title = html.unescape(str(item.get("title") or "")).strip()
        start = _parse_squarespace_start(item.get("startDate"), ctx.tz)
        if not title or start is None:
            continue
        full = item.get("fullUrl") or item.get("url")
        url = urllib.parse.urljoin(base, str(full)) if full else None
        shows.append(Show(_clean_title(title, venue), start, venue, url))
    return shows


def _capa(venue: Venue, ctx: _Context) -> list[Show]:
    """Read productions from a Tessitura WordPress REST API.

    The API exposes the production title, link, and rendered body; the
    performance date and room live in the body (not in a date field). The API
    is slow when asked for many items at once, so fetch small pages in
    parallel and keep every full date found. The parsed shows are cached for
    the response TTL: re-parsing ~30 MB of rendered bodies on every cached
    run was the single slowest venue.
    """
    cached = ctx.cache.get_response(f"capa:{venue.url}", "shows")
    if isinstance(cached, list):
        shows = _shows_from_cache(cached)
        if shows is not None:
            return shows
    base, params = _split_url(venue.url)
    per_page = int(params.get("per_page", 25))
    params["per_page"] = str(per_page)
    first = _capa_page(ctx, base, params, 1)
    if not first:
        return []
    items = list(first)
    if len(first) == per_page:
        page = 2
        # Fetch a batch at a time so a short/empty page ends the scan without
        # requesting the whole (mostly historical) catalogue.
        while page <= 40:
            batch = list(range(page, min(page + ctx.workers, 41)))
            with ThreadPoolExecutor(max_workers=ctx.workers) as pool:
                results = list(pool.map(lambda p: _capa_page(ctx, base, params, p), batch))
            stop = False
            for page_items in results:
                if not page_items:
                    stop = True
                    break
                items.extend(page_items)
                if len(page_items) < per_page:
                    stop = True
                    break
            if stop:
                break
            page += len(batch)

    shows: list[Show] = []
    for item in items:
        title = _capa_title(item)
        if not title:
            continue
        link = item.get("link")
        content = ((item.get("content") or {}).get("rendered") or "")
        content = html.unescape(content).replace("\xa0", " ")
        for match in _CAPA_DATE.finditer(content):
            parsed = _parse_capa_date(match, ctx.tz)
            if parsed is None:
                continue
            start, time_known = parsed
            room = _capa_room(content, match.end())
            item_venue = venue
            if room and room.casefold() != venue.name.casefold():
                item_venue = Venue(
                    room,
                    venue.adapter,
                    venue.url,
                    venue.latitude,
                    venue.longitude,
                    venue.kind,
                )
            shows.append(
                Show(
                    _clean_title(title, venue),
                    start,
                    item_venue,
                    link,
                    time_known=time_known,
                )
            )
    shows = _dedupe(shows)
    ctx.cache.set_response(f"capa:{venue.url}", "shows", [_show_to_cache(s) for s in shows])
    return shows


def _show_to_cache(show: Show) -> dict[str, Any]:
    venue = show.venue
    return {
        "title": show.title,
        "start": show.start.isoformat(),
        "url": show.url,
        "time_known": show.time_known,
        "venue": {
            "name": venue.name,
            "adapter": venue.adapter,
            "url": venue.url,
            "latitude": venue.latitude,
            "longitude": venue.longitude,
            "kind": venue.kind,
        },
    }


def _shows_from_cache(data: list[Any]) -> list[Show] | None:
    """Rebuild shows from a parsed cache entry; None if malformed."""
    shows: list[Show] = []
    try:
        for entry in data:
            raw = entry["venue"]
            venue = Venue(
                raw["name"],
                raw["adapter"],
                raw["url"],
                raw.get("latitude"),
                raw.get("longitude"),
                raw.get("kind", "music"),
            )
            shows.append(
                Show(
                    entry["title"],
                    datetime.fromisoformat(entry["start"]),
                    venue,
                    entry.get("url"),
                    time_known=bool(entry.get("time_known", True)),
                )
            )
    except (KeyError, TypeError, ValueError):
        return None
    return shows


def _capa_page(
    ctx: _Context, base: str, params: dict[str, Any], page: int
) -> list[dict]:
    try:
        payload = ctx.fetch_json(base, {**params, "page": page})
    except HTTPError as exc:
        if exc.status == 404:
            # The probe past the last page is a permanent miss; cache the
            # empty result so cached runs don't re-fetch it (with rate
            # limiter sleeps) every time. Transient errors stay uncached.
            ctx.cache.set_response(
                _cache_key(base, {**params, "page": page}), "json", []
            )
        return []
    except (OSError, ValueError):
        return []
    return payload if isinstance(payload, list) else []


def _capa_title(item: dict) -> str:
    title = item.get("title")
    if isinstance(title, dict):
        title = title.get("rendered")
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(title or "")))
    return " ".join(text.split())


def _parse_capa_date(match: re.Match[str], tz: tzinfo) -> tuple[datetime, bool] | None:
    month, day, year = match.group("month"), match.group("day"), match.group("year")
    hour, minute, ampm = match.group("hour"), match.group("minute"), match.group("ampm")
    try:
        if hour and minute and ampm:
            parsed = datetime.strptime(
                f"{month} {day} {year} {hour}:{minute} {ampm.upper()}",
                "%B %d %Y %I:%M %p",
            )
            return parsed.replace(tzinfo=tz), True
        parsed = datetime.strptime(f"{month} {day} {year}", "%B %d %Y")
        return parsed.replace(hour=20, minute=0, tzinfo=tz), False
    except ValueError:
        return None


def _capa_room(content: str, start: int) -> str | None:
    """Find the room heading that follows the performance date, if any."""
    for match in _CAPA_ROOM.finditer(content, start):
        if match.start() - start > 5000:
            break
        name = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).split())
        if (
            name
            and len(name) <= 80
            and any(word in name.casefold() for word in _CAPA_VENUE_WORDS)
        ):
            return name
    return None


def _nfl_events(venue: Venue, ctx: _Context) -> list[Show]:
    """Read an NFL club event calendar (stadium concerts, etc.)."""
    text = ctx.fetch_text(venue.url)
    today = ctx.now.date()
    shows: list[Show] = []
    for match in _NFL_CARD.finditer(text):
        start = _nfl_start(match.group("date"), ctx.tz, today)
        if start is None:
            continue
        when, time_known = start
        link = urllib.parse.urljoin(venue.url, html.unescape(match.group("link")))
        fallback = _strip_tags(match.group("title"))
        title = _with_support(_nfl_title(link, fallback, ctx), match.group("summary") or "")
        if not title:
            continue
        room = _strip_tags(match.group("location"))
        item_venue = venue
        if room and room.casefold() != venue.name.casefold():
            item_venue = Venue(
                room,
                venue.adapter,
                venue.url,
                venue.latitude,
                venue.longitude,
                venue.kind,
            )
        shows.append(Show(title, when, item_venue, link, time_known=time_known))
    return _dedupe(shows)


def _strip_tags(value: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", value))
    return " ".join(text.split())


def _nfl_start(raw: str, tz: tzinfo, today: date) -> tuple[datetime, bool] | None:
    match = _NFL_DATE.match(raw.strip())
    if match is None:
        return None
    try:
        month = datetime.strptime(match.group("month").title(), "%b").month
        day = int(match.group("day"))
    except ValueError:
        return None
    year = today.year
    try:
        if date(year, month, day) < today:
            year += 1
        if match.group("time"):
            clock = datetime.strptime(match.group("time").strip().upper(), "%I:%M %p").time()
            return datetime.combine(date(year, month, day), clock, tzinfo=tz), True
        return datetime(year, month, day, 20, 0, tzinfo=tz), False
    except ValueError:
        return None


def _nfl_title(url: str, fallback: str, ctx: _Context) -> str:
    try:
        page = ctx.fetch_text(url)
    except HTTPError:
        return fallback
    match = re.search(r"<title[^>]*>(.*?)</title>", page, re.DOTALL | re.IGNORECASE)
    if match is None:
        return fallback
    return _strip_tags(match.group(1)) or fallback


def _opendate(venue: Venue, ctx: _Context) -> list[Show]:
    """Read an Opendate public venue listing and follow its next-page links."""
    shows: list[Show] = []
    url: str | None = venue.url
    visited: set[str] = set()
    pages = 0
    while url and url not in visited and pages < ctx.max_pages:
        visited.add(url)
        pages += 1
        text = ctx.fetch_text(url)
        shows.extend(_shows_from_opendate(text, url, venue, ctx.tz))
        next_url = None
        for tag in _A_TAG.finditer(text):
            if not _OPENDATE_REL_NEXT.search(tag.group(0)):
                continue
            href = _ATTR_HREF.search(tag.group(0))
            if href is not None:
                candidate = urllib.parse.urljoin(url, html.unescape(href.group(1)))
                if candidate not in visited:
                    next_url = candidate
                    break
        url = next_url
    return _dedupe(shows)


def _shows_from_opendate(text: str, page_url: str, venue: Venue, tz: tzinfo) -> list[Show]:
    shows: list[Show] = []
    for card in _OPENDATE_CARD.split(text)[1:]:
        title_match = _OPENDATE_TITLE.search(card)
        date_match = _OPENDATE_DATE.search(card)
        if title_match is None or date_match is None:
            continue
        title = _strip_tags(title_match.group(2))
        if not title:
            continue
        start = _parse_day(_strip_tags(date_match.group(1)), tz)
        if start is None:
            continue
        time_known = False
        show_time = _OPENDATE_SHOW_TIME.search(card)
        if show_time is not None:
            try:
                clock = datetime.strptime(show_time.group(1).strip().upper(), "%I:%M %p").time()
            except ValueError:
                clock = None
            if clock is not None:
                start = start.replace(hour=clock.hour, minute=clock.minute)
                time_known = True
        link = urllib.parse.urljoin(page_url, html.unescape(title_match.group(1)))
        shows.append(Show(title, start, venue, link, time_known=time_known))
    return shows


def _rss(venue: Venue, ctx: _Context) -> list[Show]:
    return _shows_from_rss(ctx.fetch_text(venue.url), venue, ctx.tz)


def _rss_rendered(venue: Venue, ctx: _Context) -> list[Show]:
    text = ctx.render_html(venue.url)
    # Chrome's XML viewer wraps the feed in <pre> with escaped markup.
    pre = re.search(r"<pre[^>]*>(.*?)</pre>", text, re.DOTALL | re.IGNORECASE)
    if pre is not None:
        text = html.unescape(pre.group(1))
    return _shows_from_rss(text, venue, ctx.tz)


def _shows_from_rss(text: str, venue: Venue, tz: tzinfo) -> list[Show]:
    root = ET.fromstring(text)
    shows: list[Show] = []
    for item in root.iter():
        if _local(item.tag) != "item":
            continue
        title = _child_text(item, "title")
        start = _rss_start(item, tz)
        if not title or start is None:
            continue
        when, time_known = start
        place = _child_text(item, "venue") or _child_text(item, "location")
        item_venue = venue
        if place and place.casefold() != venue.name.casefold():
            item_venue = Venue(
                place,
                venue.adapter,
                venue.url,
                venue.latitude,
                venue.longitude,
                venue.kind,
            )
        full_title = _with_support(
            html.unescape(title), _child_text(item, "description") or ""
        )
        link = _child_text(item, "link")
        shows.append(Show(full_title, when, item_venue, link, time_known=time_known))
        # Carbonhouse represents a two-night run as one item whose enddate is
        # exactly 24 hours after startdate; add the second night too.
        end_raw = _child_text(item, "enddate")
        if end_raw and time_known:
            end = _parse_iso(end_raw, tz)
            if end is not None and end[0] - when == timedelta(days=1):
                shows.append(
                    Show(
                        full_title,
                        when + timedelta(days=1),
                        item_venue,
                        link,
                        time_known=True,
                    )
                )
    return _dedupe(shows)


def _with_support(title: str, blurb: str) -> str:
    """Append a "with X" support clause from an event blurb, when present."""
    if not blurb:
        return title
    plain = _strip_tags(blurb)
    for pattern in (_SUPPORT_KEYWORD, _SUPPORT_CAPITAL):
        match = pattern.search(plain)
        if match is None:
            continue
        acts = " ".join(match.group(1).split()).strip(" ,;:-")
        acts = re.split(
            r"\s+(?:show starts|doors|tickets)\b", acts, maxsplit=1, flags=re.IGNORECASE
        )[0].strip(" ,;:-")
        if acts and acts.casefold() not in title.casefold():
            return f"{title} (with {acts})"
    return title


def _rss_start(item: ET.Element, tz: tzinfo) -> tuple[datetime, bool] | None:
    raw = _child_text(item, "startdate") or _child_text(item, "datetime")
    if raw:
        parsed = _parse_rss_datetime(raw, tz)
        if parsed is not None:
            return parsed
    day = _child_text(item, "date")
    if day:
        clock = _child_text(item, "time")
        parsed = _parse_rss_datetime(f"{day}, {clock}" if clock else day, tz)
        if parsed is not None:
            return parsed
    # Events Manager / standard RSS feeds can put the event start in pubDate.
    pub_date = _child_text(item, "pubDate")
    if pub_date:
        try:
            parsed_dt = parsedate_to_datetime(pub_date)
        except (TypeError, ValueError):
            parsed_dt = None
        if parsed_dt is not None:
            if parsed_dt.tzinfo is None:
                parsed_dt = parsed_dt.replace(tzinfo=UTC)
            return parsed_dt.astimezone(tz), True
    return None


def _parse_rss_datetime(value: str, tz: tzinfo) -> tuple[datetime, bool] | None:
    raw = " ".join(value.split())
    iso = _parse_iso(raw, tz)
    if iso is not None:
        return iso
    for fmt in (
        "%a, %b %d, %Y, %I:%M%p",
        "%a, %B %d, %Y, %I:%M%p",
        "%a, %b %d, %Y, %I:%M %p",
        "%a, %B %d, %Y, %I:%M %p",
        "%a, %b %d, %Y",
        "%a, %B %d, %Y",
    ):
        try:
            parsed = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if "%I" in fmt:
            return parsed.replace(tzinfo=tz), True
        return parsed.replace(hour=20, minute=0, tzinfo=tz), False
    return None


def _mrsmalls(venue: Venue, ctx: _Context) -> list[Show]:
    shows: list[Show] = []
    for room in _MRSMALLS_ROOMS:
        text = ctx.fetch_text(f"https://mrsmalls.com/listing/upcoming-{room}-events/")
        for match in _MS_EVENT.finditer(text):
            raw_date, url, raw_title = match.groups()
            start = _parse_ms_date(raw_date, ctx.tz)
            title = _clean_ms_title(raw_title)
            if title and start is not None:
                shows.append(Show(title, start, venue, html.unescape(url), time_known=True))
    return _dedupe(shows)


def _clean_ms_title(raw: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    text = re.sub(r"\s+", " ", text).strip()
    text = re.split(r"\s+(?:special guests?|support)\s*:", text, maxsplit=1, flags=re.IGNORECASE)[0]
    return text.strip()


def _parse_ms_date(value: str, tz: tzinfo) -> datetime | None:
    for fmt in ("%B %d, %Y %I:%M %p", "%B %d, %Y %I %p"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def _jsonld_listing(venue: Venue, ctx: _Context) -> list[Show]:
    text = ctx.fetch_text(venue.url)
    links = _event_links(text, venue.url)
    # Some listings paginate ``/shows/page/N/``. Follow the
    # numbered pages while they keep adding new event links.
    for page_url in _pagination_links(text, venue.url)[:20]:
        if len(links) >= ctx.max_pages:
            break
        try:
            page_text = ctx.fetch_text(page_url)
        except HTTPError:
            break
        new = [url for url in _event_links(page_text, page_url) if url not in links]
        if not new:
            break
        links.extend(new)
    return ctx.shows_for_pages(venue, links)


def _pagination_links(text: str, base: str) -> list[str]:
    netloc = urllib.parse.urlsplit(base).netloc
    links: list[str] = []
    for href in _PAGE_LINK.findall(text):
        url = urllib.parse.urljoin(base, html.unescape(href))
        parts = urllib.parse.urlsplit(url)
        if parts.netloc != netloc or url.rstrip("/") == base.rstrip("/"):
            continue
        links.append(urllib.parse.urlunsplit(parts._replace(query="", fragment="")))
    return list(dict.fromkeys(links))


def _event_links(text: str, base: str) -> list[str]:
    netloc = urllib.parse.urlsplit(base).netloc
    links: list[str] = []
    for href in _HREF.findall(text):
        url = urllib.parse.urljoin(base, html.unescape(href))
        parts = urllib.parse.urlsplit(url)
        if parts.netloc != netloc or not _EVENT_PATH.search(parts.path):
            continue
        if _NON_EVENT_PATH.search(parts.path):
            continue
        clean = urllib.parse.urlunsplit(parts._replace(query="", fragment=""))
        if clean.rstrip("/") == base.rstrip("/"):
            continue
        links.append(clean)
    return list(dict.fromkeys(links))


def _jsonld_sitemap(venue: Venue, ctx: _Context) -> list[Show]:
    today = ctx.now.date()
    entries = _sitemap_entries(venue.url, ctx)
    # Some calendars publish every show at a dated URL and also keep
    # undated slugs for old events. If dated URLs exist, trust only those and
    # skip the archive rather than following stale lastmod stamps.
    dated_sitemap = any(_date_in_path(loc) is not None for loc, _ in entries)
    urls: list[str] = []
    for loc, lastmod in entries:
        dated = _date_in_path(loc)
        if dated_sitemap:
            if dated is not None and dated >= today:
                urls.append(loc)
        elif ctx.cache.has(loc) or _recent(lastmod, today):
            urls.append(loc)
        if len(urls) >= ctx.max_pages:
            break
    return ctx.shows_for_pages(venue, urls)


def _sitemap_entries(url: str, ctx: _Context, depth: int = 0) -> list[tuple[str, str | None]]:
    if depth > 2:
        return []
    root = ET.fromstring(ctx.fetch_text(url))
    if _local(root.tag) == "sitemapindex":
        entries: list[tuple[str, str | None]] = []
        for node in root:
            loc = _child_text(node, "loc")
            if not loc or "event" not in loc.casefold():
                continue
            try:
                entries.extend(_sitemap_entries(loc, ctx, depth + 1))
            except HTTPError as exc:
                print(f"  feeds: skipping child sitemap {loc} ({exc})", file=sys.stderr)
        return entries
    entries = []
    for node in root:
        if _local(node.tag) != "url":
            continue
        loc = _child_text(node, "loc")
        if loc:
            entries.append((loc, _child_text(node, "lastmod")))
    return entries


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(node: ET.Element, name: str) -> str | None:
    for child in node:
        if _local(child.tag) == name:
            return (child.text or "").strip() or None
    return None


def _date_in_path(url: str) -> date | None:
    match = _DATE_IN_PATH.search(urllib.parse.urlsplit(url).path)
    if not match:
        return None
    try:
        return date(*map(int, match.groups()))
    except ValueError:
        return None


def _recent(lastmod: str | None, today: date) -> bool:
    if not lastmod:
        return False
    try:
        modified = date.fromisoformat(lastmod[:10])
    except ValueError:
        return False
    return modified >= today - timedelta(days=_SITEMAP_RECENT_DAYS)


def _jsonld_rendered(venue: Venue, ctx: _Context) -> list[Show]:
    """Render a JS/bot-protected listing, then read its JSON-LD.

    Some listings embed every event's JSON-LD in the rendered page (Roxian);
    others only link to event pages (City Winery). For the latter, plain HTTP
    is tried first and a rendered fetch is used only when it yields no events.
    """
    listing = ctx.render_html(venue.url)
    shows = _shows_from_html(listing, venue, ctx.tz)
    if shows:
        return shows
    return _shows_from_rendered_pages(venue, _rendered_event_links(listing, venue.url), ctx)


def _shows_from_html(text: str, venue: Venue, tz: tzinfo) -> list[Show]:
    return [s for node in _jsonld_nodes(text) if (s := _show_from_node(node, venue, tz))]


def _rendered_event_links(text: str, base: str) -> list[str]:
    netloc = urllib.parse.urlsplit(base).netloc
    links: list[str] = []
    for href in _HREF.findall(text):
        url = urllib.parse.urljoin(base, html.unescape(href))
        parts = urllib.parse.urlsplit(url)
        if not _EVENT_PATH.search(parts.path) or _NON_EVENT_PATH.search(parts.path):
            continue
        if parts.netloc != netloc and not _cross_host_event(parts):
            continue
        clean = urllib.parse.urlunsplit(parts._replace(query="", fragment=""))
        if clean.rstrip("/") != base.rstrip("/"):
            links.append(clean)
    return list(dict.fromkeys(links))


def _cross_host_event(parts: urllib.parse.SplitResult) -> bool:
    host = parts.netloc.casefold()
    if any(host == blocked or host.endswith("." + blocked) for blocked in _BLOCKED_EVENT_HOSTS):
        return False
    return bool(re.match(r"/events?/[^/]+", parts.path, re.IGNORECASE))


def _shows_from_rendered_pages(
    venue: Venue, urls: Iterable[str], ctx: _Context
) -> list[Show]:
    shows: list[Show] = []
    for url in list(dict.fromkeys(urls))[: ctx.max_pages]:
        shows.extend(_shows_from_rendered_page(url, venue, ctx))
    return shows


def _shows_from_rendered_page(url: str, venue: Venue, ctx: _Context) -> list[Show]:
    # Ticket hosts (e.g. City Winery -> vivenu) serve JSON-LD directly; skip
    # the browser when a plain fetch already works.
    try:
        shows = ctx.shows_from_page(url, venue)
    except HTTPError:
        shows = []
    if shows:
        return shows
    key = "browser:" + url
    nodes = ctx.cache.get(key)
    if nodes is None:
        nodes = _jsonld_nodes(ctx.render_html(url))
        ctx.cache.set(key, nodes)
    return [s for node in nodes if (s := _show_from_node(node, venue, ctx.tz))]


def _calendar_rendered(venue: Venue, ctx: _Context) -> list[Show]:
    """Render a calendar listing whose cards carry ``Title - Ddd, Month DD, YYYY``."""
    text = ctx.render_html(venue.url)
    shows: list[Show] = []
    for tag in _A_TAG.findall(text):
        href = _ATTR_HREF.search(tag)
        title = _ATTR_TITLE.search(tag)
        if href is None or title is None:
            continue
        match = _DATED_TITLE.match(html.unescape(title.group(1)).strip())
        if match is None:
            continue
        start = _parse_dated_title(match.group("day"), ctx.tz)
        name = html.unescape(match.group("name")).strip()
        if not name or start is None:
            continue
        url = urllib.parse.urljoin(venue.url, html.unescape(href.group(1)))
        shows.append(Show(name, start, venue, url, time_known=False))
    return _dedupe(shows)


def _parse_dated_title(value: str, tz: tzinfo) -> datetime | None:
    for fmt in _DATED_TITLE_FORMATS:
        try:
            return datetime.strptime(value, fmt).replace(hour=20, tzinfo=tz)
        except ValueError:
            continue
    return None


def _livenation_performers(text: str) -> dict[tuple[str, str], list[str]]:
    """Map ``(YYYY-MM-DD, normalized event name)`` to JSON-LD performers."""
    out: dict[tuple[str, str], list[str]] = {}
    for node in _jsonld_nodes(text):
        if not _is_event(node.get("@type")):
            continue
        name = str(node.get("name") or "").strip()
        start = _parse_iso(node.get("startDate"), UTC)
        performers = node.get("performers")
        if not name or start is None or not isinstance(performers, list):
            continue
        names = [
            str(p.get("name")).strip()
            for p in performers
            if isinstance(p, dict) and p.get("name")
        ]
        if names:
            out[(start[0].date().isoformat(), normalize(name))] = names
    return out


def _livenation(venue: Venue, ctx: _Context) -> list[Show]:
    """Read events embedded in a Live Nation venue page's Next.js payload.

    The payload's ``name`` is the headliner only (e.g. ``Creed - the ONE
    tour``); openers live in the page's JSON-LD ``performers`` array, so
    those are appended to the title for matching, mirroring
    ``_with_support``.
    """
    text = ctx.fetch_text(venue.url)
    performers_by_date = _livenation_performers(text)
    shows: list[Show] = []
    for match in _LN_DATE.finditer(text):
        before = text[max(0, match.start() - 900) : match.start()]
        names = list(_LN_NAME.finditer(before))
        if not names:
            continue
        name_match = names[-1]
        title = _decode_next_string(name_match.group(1))
        if not title or _LN_SKIP.search(title):
            continue
        extra = [
            performer
            for performer in performers_by_date.get(
                (match.group(1), normalize(title)), []
            )
            if normalize(performer) not in normalize(title)
        ]
        if extra:
            title = f"{title} (with {', '.join(extra)})"
        time_match = _LN_TIME.search(text[match.end() : match.end() + 300])
        time_raw = time_match.group(1) if time_match else "20:00:00"
        try:
            start = datetime.strptime(
                f"{match.group(1)} {time_raw}", "%Y-%m-%d %H:%M:%S"
            ).replace(tzinfo=ctx.tz)
        except ValueError:
            continue
        time_known = True
        if time_raw in ("00:00:00", "00:00:01"):
            start = start.replace(hour=20, minute=0, second=0)
            time_known = False
        link = None
        url_match = _LN_URL.search(before[name_match.end() :])
        if url_match is not None:
            link = _decode_next_string(url_match.group(1)) or None
        shows.append(Show(title, start, venue, link, time_known=time_known))
    return _dedupe(shows)


def _decode_next_string(raw: str) -> str:
    try:
        return str(json.loads(f'"{raw}"'))
    except json.JSONDecodeError:
        return raw.replace('\\"', '"')


def _webflow_calendar(venue: Venue, ctx: _Context) -> list[Show]:
    """Read a Webflow listing's embedded FullCalendar event cards."""
    text = ctx.fetch_text(venue.url)
    shows: list[Show] = []
    for match in _WEBFLOW_CARD.finditer(text):
        title = " ".join(_strip_tags(match.group(1)).split())
        raw_date = " ".join(_strip_tags(match.group(2)).split())
        start = _parse_day(raw_date, ctx.tz)
        if not title or start is None:
            continue
        link = urllib.parse.urljoin(venue.url, html.unescape(match.group(3)))
        shows.append(Show(title, start, venue, link, time_known=False))
    return _dedupe(shows)


def _html_table(venue: Venue, ctx: _Context) -> list[Show]:
    """Read simple HTML table rows whose first two cells are date and title."""
    text = ctx.fetch_text(venue.url)
    shows: list[Show] = []
    for row in _TABLE_ROW.findall(text):
        cells = _TABLE_CELL.findall(row)
        if len(cells) < 2:
            continue
        raw_date = " ".join(_strip_tags(cells[0]).split())
        title = " ".join(html.unescape(_strip_tags(cells[1])).split())
        start = _parse_table_date(raw_date, ctx.tz)
        if not title or start is None:
            continue
        link_match = re.search(r'href=["\']([^"\']+)["\']', row, re.IGNORECASE)
        link = None
        if link_match is not None:
            link = urllib.parse.urljoin(venue.url, html.unescape(link_match.group(1)))
        shows.append(Show(title, start, venue, link, time_known=False))
    return _dedupe(shows)


def _parse_table_date(value: str, tz: tzinfo) -> datetime | None:
    for fmt in _TABLE_DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).replace(hour=20, tzinfo=tz)
        except ValueError:
            continue
    return None


def _embedded_ical(venue: Venue, ctx: _Context) -> list[Show]:
    """Read data:text/calendar VEVENT links from event detail pages."""
    listing = ctx.fetch_text(venue.url)
    parts = urllib.parse.urlsplit(venue.url)
    listing_path = parts.path.rstrip("/")
    parent = listing_path.rsplit("/", 1)[0] + "/"
    pages: list[str] = []
    for href in _HREF.findall(listing):
        url = urllib.parse.urljoin(venue.url, html.unescape(href))
        url_parts = urllib.parse.urlsplit(url)
        if url_parts.netloc != parts.netloc:
            continue
        if not url_parts.path.startswith(parent):
            continue
        if url_parts.path.rstrip("/") in (listing_path, parent.rstrip("/")):
            continue
        clean = urllib.parse.urlunsplit(url_parts._replace(query="", fragment=""))
        if clean not in pages:
            pages.append(clean)
    shows: list[Show] = []
    for page_url in pages[: ctx.max_pages]:
        try:
            page = ctx.fetch_text(page_url)
        except HTTPError:
            continue
        for raw_href in _DATA_ICAL_HREF.findall(page):
            href = html.unescape(raw_href)
            _, _, payload = href.partition(",")
            if not payload:
                continue
            ical = urllib.parse.unquote(payload)
            for block in re.findall(
                r"BEGIN:VEVENT(.*?)END:VEVENT", ical, re.DOTALL | re.IGNORECASE
            ):
                props: dict[str, str] = {}
                for line in block.splitlines():
                    line = line.strip()
                    if ":" not in line:
                        continue
                    key, value = line.split(":", 1)
                    props.setdefault(key.split(";", 1)[0].upper(), value)
                title = props.get("SUMMARY", "").strip()
                raw_start = props.get("DTSTART", "").strip()
                if not title or not raw_start:
                    continue
                start: datetime | None = None
                time_known = True
                for fmt, has_time in (
                    ("%Y%m%dT%H%M%S", True),
                    ("%Y%m%d", False),
                ):
                    try:
                        start = datetime.strptime(raw_start, fmt).replace(tzinfo=ctx.tz)
                    except ValueError:
                        continue
                    if not has_time:
                        start = start.replace(hour=20, minute=0)
                        time_known = False
                    break
                if start is None:
                    continue
                shows.append(Show(title, start, venue, page_url, time_known=time_known))
    return _dedupe(shows)


def _jsonld_nodes(text: str) -> list[dict]:
    nodes: list[dict] = []
    for block in _LD_JSON.findall(text):
        try:
            payload = json.loads(block)
        except json.JSONDecodeError:
            continue
        nodes.extend(_flatten(payload))
    return nodes


def _flatten(node: Any) -> list[dict]:
    if isinstance(node, list):
        out: list[dict] = []
        for item in node:
            out.extend(_flatten(item))
        return out
    if not isinstance(node, dict):
        return []
    out = [node]
    graph = node.get("@graph")
    if graph is not None:
        out.extend(_flatten(graph))
    return out


def _show_from_node(node: dict, venue: Venue, tz: tzinfo) -> Show | None:
    if not _is_event(node.get("@type")):
        return None
    title = _clean_title(html.unescape(str(node.get("name") or "")), venue)
    start = _parse_iso(node.get("startDate"), tz)
    if not title or start is None:
        return None
    when, time_known = start
    return Show(title, when, venue, _offer_url(node), time_known=time_known)


def _is_event(value: Any) -> bool:
    types = value if isinstance(value, list) else [value]
    return any("Event" in str(item) for item in types)


def _offer_url(node: dict) -> str | None:
    offers = node.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if isinstance(offers, dict) and offers.get("url"):
        return str(offers["url"])
    url = node.get("url")
    return str(url) if url else None


def _parse_iso(value: Any, tz: tzinfo) -> tuple[datetime, bool] | None:
    if not value:
        return None
    raw = str(value).strip()
    if raw.upper().endswith("UTC"):
        raw = raw[:-3].strip()
    raw = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if ":" not in raw:
        return parsed.replace(hour=20, tzinfo=tz), False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed, True


def _clean_title(title: str, venue: Venue) -> str:
    """Drop site suffixes like ``Show Name — Venue``."""
    for sep in (" — ", " – ", " | "):
        if sep not in title:
            continue
        head, tail = title.rsplit(sep, 1)
        tail_norm, venue_norm = normalize(tail), normalize(venue.name)
        if tail_norm and venue_norm and (tail_norm in venue_norm or venue_norm in tail_norm):
            return head.strip()
    return " ".join(title.split())


def _parse_promowest_start(item: dict, tz: tzinfo) -> datetime | None:
    raw = item.get("time_show") or item.get("date")
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if value.time() == dtime(0, 0) and item.get("time_show") is None:
        value = value.replace(hour=20)
    return value.replace(tzinfo=tz)


def _parse_tribe_start(item: dict, tz: tzinfo) -> tuple[datetime | None, bool]:
    raw = item.get("start_date")
    if not raw:
        return None, True
    try:
        value = datetime.fromisoformat(str(raw))
    except ValueError:
        return None, True
    if item.get("all_day"):
        return value.replace(hour=20, tzinfo=tz), False
    return value.replace(tzinfo=tz), True


def _parse_squarespace_start(value: Any, tz: tzinfo) -> datetime | None:
    try:
        millis = int(value)
    except (TypeError, ValueError):
        return None
    try:
        return datetime.fromtimestamp(millis / 1000, tz=tz)
    except (OverflowError, OSError, ValueError):
        return None


def _parse_day(value: str, tz: tzinfo) -> datetime | None:
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(value, fmt).replace(hour=20, tzinfo=tz)
        except ValueError:
            continue
    return None


def _split_url(url: str) -> tuple[str, dict[str, str]]:
    parts = urllib.parse.urlsplit(url)
    base = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return base, dict(urllib.parse.parse_qsl(parts.query))


def _dedupe(shows: list[Show]) -> list[Show]:
    seen: set[tuple[str, str, str]] = set()
    out: list[Show] = []
    for show in shows:
        key = (show.venue.name.casefold(), show.start.isoformat(), show.title.casefold())
        if key in seen:
            continue
        seen.add(key)
        out.append(show)
    return out


_ADAPTERS = {
    "wp-posts": _wp_posts,
    "promowest": _promowest,
    "jsonld-listing": _jsonld_listing,
    "jsonld-sitemap": _jsonld_sitemap,
    "jsonld-rendered": _jsonld_rendered,
    "calendar-rendered": _calendar_rendered,
    "mrsmalls": _mrsmalls,
    "tribe": _tribe,
    "squarespace": _squarespace,
    "capa": _capa,
    "nfl-events": _nfl_events,
    "opendate": _opendate,
    "rss": _rss,
    "rss-rendered": _rss_rendered,
    "livenation": _livenation,
    "webflow-calendar": _webflow_calendar,
    "html-table": _html_table,
    "embedded-ical": _embedded_ical,
}
