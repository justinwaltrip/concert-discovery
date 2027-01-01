# concert-discovery

Research notes: finding a FOSS way to get "concerts near me for artists me + Marissa listen to".

- **want**: FOSS, actively maintained, concerts near me for artists we listen to
- **constraint**: no automation against Marissa's Tidal account (or mine beyond manual export); artists added to a tracker by hand if desired
- **researched**: 2026-11-29

## TL;DR

No off-the-shelf FOSS app does this. It's a ~glue-code build: a hand-curated artist list, a FOSS MusicBrainz backbone, and **venue/promoter calendars** as the concert source, with an optional FOSS Tidal bridge to make the artist list easy to maintain. Ticketmaster is kept as an optional source but is now company/partner-gated, so it is no longer the default. Everything below is current as of today.

## POC (built 2026-11-29)

Stdlib-only Python (no third-party deps). Pipeline:

`artists.txt → MusicBrainz (name → MBID, cached) → providers (Ticketmaster and/or venue feeds) → radius + window filter (home + travel cities) → Markdown digest + .ics`

`comedians.txt` uses the same venue-feed matching (and Ticketmaster's `comedy` classification when a key is set) and merges into the same digest/`.ics`, labeled `(comedy)`.

```sh
make test                              # unit tests
make demo                              # offline fixtures, no API key
make run                               # live venue calendars (needs venues.txt)
TICKETMASTER_API_KEY=... python3 -m concert_discovery --provider ticketmaster,feeds   # + TM
python3 -m concert_discovery --refresh # ignore cached feed responses, re-fetch
```

Outputs land in `out/`: `digest-YYYY-MM-DD.md` and `concerts.ics`.

Timing logs go to stderr alongside the existing progress lines: elapsed time
per artist (and per MusicBrainz lookup), per venue calendar, for the
filter/render phases, and a `timing: total:` line at the end of each run.

Tidal favorites (optional): `--sone-print` lists them, `--sync-sone` writes them into a marked
`[justin]` block in `artists.txt` (hand-written entries and other sections untouched), then runs.

```sh
SONE_MCP_URL=http://127.0.0.1:5577/<token>/mcp python3 -m concert_discovery --sone-print
SONE_MCP_URL=... python3 -m concert_discovery --sync-sone --demo
```

Sone is Linux-only, so on macOS the client talks to it inside Docker: `make sone` (details under
"Running Sone on macOS" below).

Layout: `concert_discovery/` (package), `artists.example.txt` (tracked template; copy to `artists.txt` — gitignored — and edit), `comedians.example.txt` (same, for `comedians.txt`), `venues.example.txt` (tracked venue-watchlist template; copy to `venues.txt` — gitignored), `config.toml` (home + travel cities + radius + window), `fixtures/events.json` (generic demo data, dates relative to today) plus optional gitignored `fixtures/events.local.json` for personal events (merged over the demo set), `tests/`.

Caveats: venue feeds are public web pages (no key) but site-specific adapters that can change without notice; each calendar is fetched once per run and matched locally. Ticketmaster is now company/partner-gated (free self-serve developer accounts are no longer available), so it is optional and skipped with a warning when no key is set. Finding no shows is normal for a pop-heavy list: club and mid-size rooms book indie/rock acts, while large rooms are covered by their own RSS/JSON calendars when they publish one (otherwise arena tours still live behind Ticketmaster/AXS). MusicBrainz is keyless but rate-limited (~1 req/s) and 503s under load (retried); feeds-only runs skip MBID lookups entirely (they are only needed for Ticketmaster's keyword search), so a normal run takes seconds. Real home location goes in **`config.local.toml`** (gitignored, deep-merged over `config.toml`); the tracked `[home]` is only a placeholder. `--demo` ignores the local override so fixtures always work.

## Venue feeds (built 2026-11-30; RSS added 2026-12-04)

Ticketmaster misses Etix/AXS rooms, so `--provider feeds` pulls venue calendars
directly and matches line-ups locally. This catches shows at rooms that only
publish to their own calendar, including date-only posts and PromoWest/AXS dates.

`venues.txt` (gitignored; start from `venues.example.txt`) is pipe-separated:

```text
name | adapter | url [| lat,lon [| kind]]
```

| Adapter | Site shape | Notes |
|---|---|---|
| `wp-posts` | WordPress REST: `/wp-json/wp/v2/posts`, titles `Artist ∙ Date` | venue posts carry a date but often no show time |
| `promowest` | JSON: `/api/events?venue=...`, `headline` + `date`/`time_show`/`tickets_url` | covers PromoWest/AXS rooms without an AXS client |
| `jsonld-listing` | a listing page linking to event pages with `schema.org` JSON-LD; follows `/page/N/` | point at the full list, not a 20-event homepage widget |
| `jsonld-sitemap` | XML sitemap of event pages with JSON-LD, cached on disk (sitemap-index children are followed) | handles date-prefixed event URLs |
| `jsonld-rendered` | like `jsonld-listing`, but renders the listing in headless Chrome and falls back to rendering event pages that don't serve JSON-LD | for JS-only sites and Cloudflare/Vercel bot challenges |
| `calendar-rendered` | renders a calendar of `<a title="Artist - Ddd, Month DD, YYYY">` cards in one pass | venue listing already carries the date; event pages are protected |
| `mrsmalls` | WordPress microdata on the per-room listing pages | multiple rooms per site |
| `tribe` | The Events Calendar REST: `/wp-json/tribe/events/v1/events`, `title` + `start_date`/`all_day`/`url` | works on any Events Calendar site |
| `squarespace` | Squarespace collection JSON: `<collection>?format=json`, `title` + `startDate` (epoch ms) + `fullUrl` | needs a structured events collection |
| `capa` | CAPA/Tessitura WordPress REST (`/wp-json/wp/v2/tessi_production`); title, link, and the date/room in the rendered body | reads a Tessitura-backed theatre calendar |
| `nfl-events` | NFL club event calendar cards (`__date`, detail link, `__location`); the card omits the year and its title is often a news headline | stadium concerts; the year is inferred and the detail page `<title>` is the lineup |
| `opendate` | Opendate public venue listing cards: title, date, `Show:` time, ticket link; follows `rel="next"` `?page=N` pagination | often embedded in Wix/Eventbrite venue sites; time falls back to TBA when only doors are listed |
| `rss` | RSS/Event feed: Carbonhouse `ev:startdate`, a Trust/Tessitura-style `<datetime>`/`<date>` + `<venue>`, or an Events Manager feed with event start in `<pubDate>` | date and room come from the feed; one feed can cover several theaters; Carbonhouse two-night runs (enddate = start + 24h) add both nights |
| `rss-rendered` | the same feed fetched through headless Chrome | for hosts whose WAF 406s plain HTTP |
| `livenation` | Live Nation venue page; events embedded in the Next.js payload | covers Ticketmaster-hosted shows and amphitheaters without public RSS |
| `webflow-calendar` | Webflow listing with embedded FullCalendar cards (`.title`, `.start-date`, event link) | e.g. Beachland Ballroom |
| `html-table` | simple HTML table of dated rows (date cell + title cell) | e.g. Ohio Stadium's summer concert schedule |
| `embedded-ical` | event detail pages containing `data:text/calendar` VEVENT links | e.g. Rivers Casino event center |

Coordinates are optional but needed for the radius filter. Date-only titles
render as "time TBA" and become all-day `.ics` entries (20:00 is used only for
sorting/windowing). Raw feed responses (listings, sitemaps, JSON APIs, RSS) are
cached under `cache/feeds/` for an hour (`[cache] ttl_seconds`), so a quick
re-run skips the slow fetches but still picks up newly posted shows. Parsed
JSON-LD event pages are cached for a week, CAPA's parsed shows for the
response TTL, and 404 probes (dead sitemap pages, past-the-end CAPA pages)
are negatively cached for the response TTL. `--refresh` ignores the cache and
re-fetches everything. Providers compose: `name = "feeds,ticketmaster"` in
`config.toml` (or `--provider feeds,ticketmaster`); Ticketmaster is skipped if
no key is set.

`jsonld-listing` follows numbered `/page/N/` pagination and ignores `/page/N/`
and `/feed/` as event URLs.

`jsonld-sitemap` needs the URL the site actually advertises (check
`robots.txt`); a guessed `sitemap.xml` may redirect and the `www.` host may
404. A 404 on a single retired event page is skipped rather than dropping the
whole venue.

The `*-rendered` adapters shell out to a local Chrome/Chromium
(`CONCERT_DISCOVERY_BROWSER` overrides the auto-detected binary) because some
calendars put a Vercel/Cloudflare JS challenge in front of the HTML. Rendering
adds ~5 s per page; rendered responses are cached under `cache/feeds/` for an
hour and parsed JSON-LD for a week, so repeat runs skip the browser. A missing
browser logs a per-venue error and the rest of the run continues. No Python
dependency is added.

Still open: Squarespace venues whose calendars are text blocks rather than a
structured collection, and Wix sites with neither an event sitemap nor an
Opendate venue listing.

## Comedians (built 2026-12-16)

Comedians work like artists: curate a list in gitignored `comedians.txt`
(start from `comedians.example.txt`, same sections/comments format as
`artists.txt`; override the path with `--comedians` or `[files] comedians`),
and the pipeline searches venue calendars for those names.

- Mark dedicated comedy rooms with the optional last field `| comedy` in
  `venues.txt` (default is `music`). Comedy rooms are skipped for music-artist
  matches; comedians are matched against all watched calendars, so a touring
  comic at a theater or music room is caught too.
- Matching uses the same token-aware name matcher as music (so `Joe Bartnick`
  matches `Joe Bartnick & Friends`, and tribute/cover filtering still applies).
- Comedy events are labeled `(comedy)` in the Markdown digest and get
  `CATEGORIES:Comedy` in `concerts.ics`. They share the same date window,
  home/travel radii, dedupe, and feed cache as concerts.
- Ticketmaster (when a key is configured) searches comedians with
  `classificationName=comedy`; venue feeds handle the keyless path.
- `--demo` includes one NYC placeholder comedy fixture (`fixtures/events.json`)
  matched against a comedian in the list.

```sh
python3 -m concert_discovery --comedians comedians.txt
```

## Travel cities

Any number of nearby cities can widen the search without letting the home
radius creep. Add them to gitignored `config.local.toml`:

```toml
[[travel]]
lat = 39.9526
lon = -75.1652
label = "Philadelphia, PA"
radius_km = 30          # optional; defaults to [search] radius_km
```

An event is kept when it is within *any* place's radius; the digest shows the
closest qualifying place (`90 km from Philadelphia, PA`).

## What's dead / don't build on this

- no single dominant "FOSS concerts-near-me" tool exists — searches return only stale/abandoned wrappers or non-FOSS apps; whatever we do is glue code
- **Songkick API** — acquired by Suno (AI) late 2025. Public artist-events API + `Export2Excel` lost access. Every GitHub wrapper is archived/frozen (e.g. `songkickr` archived, `python-songkick` last push 2015). Do not use.
- **Bandsintown API** — reportedly moved to **partner-only** access in 2025; the old free `app_id=codingbootcamp` trick likely no longer works. GitHub wrappers are dead (last pushes 2018–2019). Verify before betting on it.
- **tidalapi** (any of the orgs) — 404 / 2021 / archived. Not a path.
- **Ticketmaster Discovery API** — as of 2026-11-30 self-serve developer accounts now require a company/partner; keep it only if you already have access. Venue feeds are the default instead.
- **Concert Archives** (`concertarchives.org`) — has the data (e.g. a band's full 2027 tour) but **not usable as a provider**: no public API (`/data-requests` only offers paid/licensed exports), the `/terms-of-use` "Automated Access and Data Use" clause explicitly bans bots/scrapers that build a dataset or feed a competing/aggregator product, and scripted requests 403 (bot protection). It's unverified user-generated past-concert data with resale-only ticket links. **Legit use:** manually read a band's upcoming list to *seed* `venues.txt` — not in the pipeline.

## The Tidal bridge (only if you want Tidal auto-pull on *your* machine)

- `lullabyX/Sone` — 561⭐, **GPL-3.0**, pushed **2026-11-24** (genuinely alive), nix flake. Native Tauri Tidal client (Linux).
- It ships a **built-in MCP server** (default **off**, HTTP, default port **5577**, token = auto-UUID in settings). Tools include:
  - `get_favorite_artists` ← "the user's favorite artists" (this is the usable "do I listen to this?" list)
  - `get_favorite_albums`, `get_favorite_tracks`
  - `get_user_playlists`, `get_playlist_tracks`
  - `get_artist_top_tracks`, `search_tracks/albums/artists`
- Implication: if *you* run Sone on your Linux box, "get my Tidal favorites as a list" is a one-call MCP `tools/call` — no reverse-engineering. Enable MCP in Sone settings, grab its token, then reach it over `ssh -L 5577:127.0.0.1:5577 <host>` and call `http://127.0.0.1:5577/<token>/mcp`; it binds loopback only, so `http://<linux-host>:5577` does not work.
- Still **does not** solve the concert half; it only replaces the manual artist list.
- **POC client built 2026-11-29**: `concert_discovery/sone.py` speaks streamable-HTTP JSON-RPC
  (initialize → `tools/call get_favorite_artists`, paged 100 at a time) with stdlib only. Token goes in
  the URL path (`/ <token> /mcp`) or `--sone-token`/`SONE_MCP_TOKEN`; URL from `--sone-url`/`SONE_MCP_URL`.

### Running Sone on macOS (Docker)

There is no macOS build, and no headless mode to lean on: the MCP server is started by the GUI app,
only after a Tidal login, and it binds `127.0.0.1:5577`. So the mac path is the prebuilt Linux build in
a container with a virtual display (`sone-container/`, driven by `make sone`):

```sh
make sone                    # build + run as container "sone" (VNC 5900, MCP 5577)
open vnc://localhost:5900    # VNC password "sone" (VNC_PASSWORD overrides)
```

In the VNC window use the **Login Code** tab (nothing inside the container can open a browser), approve
the code once at link.tidal.com, then Settings → MCP → enable. `make sone-token` prints the URL:

```sh
SONE_MCP_URL=$(make -s sone-token) python3 -m concert_discovery --sone-print
```

Port layout: host `5577` → container `5578` (socat) → container `127.0.0.1:5577` (Sone). The forwarder
is needed because a published port targets the container IP, not its loopback, and binding `5577` in the
container directly makes Sone's own bind fail with `EADDRINUSE`. Caveats: amd64 under Rosetta, no audio
device in the container (irrelevant for MCP), login/settings live in the `sone-config` volume. Verified
end-to-end on macOS: `--sone-print` returned 70 favorite artists.

## Artist list source (pick one)

1. **Manual curated list** (recommended) — a text/YAML file of ~15–40 artists, dedup'd across me + Marissa. Zero fragile deps. Maintains itself as a file; add/remove by hand whenever, including Marissa's tastes.
2. **Sone MCP `get_favorite_artists`** — auto, but only for *your* Tidal; you'd paste Marissa's favorites in manually anyway. Extra moving part, no benefit unless your library changes a lot.

## Concert source (verified 2026-11-29)

- **setlist.fm API** — **cannot provide upcoming concerts.** Its API exposes only past setlists (`/artist/{mbid}/setlists`), artists, cities, and songs; there is no events/upcoming endpoint. It also needs a key (401/403 keyless). Rule it out for discovery; keep as possible "what did they play last time" enrichment later.
- **Ticketmaster Discovery API** — formerly the POC source; now **company/partner-gated**, so self-serve use is not available. Still supported via `TICKETMASTER_API_KEY` for anyone with access, and its per-artist search remains the best arena-tour coverage.
- **Bandsintown** — `rest.bandsintown.com` returns **403** keyless (partner-only), confirmed today. Dead for us.
- **SeatGeek** — 403 keyless (needs client_id). Dead for us.
- **MusicBrainz** — keyless and working; use as the name → MBID resolver / canonicalizer.
- Other keyless options checked and rejected: Gigora (deployment disabled, HTTP 402), Lineup Atlas / Things Toronto / Bushdrum (regional + venue/location-based, not artist-tracked).

## Proposed shape (if you build it)

- artist list (file) → MusicBrainz (name → MBID) → setlist.fm (upcoming events, date window) → filter by home location/radius → output
- output options: Obsidian note, `.ics` calendar, RSS/markdown digest; run via launchd/cron
- all FOSS data backbone (MusicBrainz); only setlist.fm/Bandsintown are closed + key-gated
- Marissa's artists: a section in the same artist file — no account access needed

## Open decisions

- [x] Concert source — Ticketmaster (setlist.fm ruled out: no upcoming endpoint; Bandsintown/SeatGeek 403)
- [x] Home location + radius — set in gitignored `config.local.toml` (kept out of git); radius in `config.toml`/local
- [x] Output — Markdown digest + `.ics` (both implemented; Obsidian note / RSS still possible)
- [x] Artist list — hand-curated `artists.txt` (Sone MCP remains an optional auto-fill for Justin's half)
- [x] Etix/indie coverage — venue feed provider with `wp-posts`, `promowest`, `jsonld-listing`, `jsonld-sitemap`, `mrsmalls`, `tribe`, `squarespace`, `rss`; Squarespace/Wix rooms without structured event data still open
- [x] Large-room coverage — `rss`/`rss-rendered` adapters read arena/theater event feeds; JS-only casino calendars still need a bespoke adapter
- [x] Travel — `[[travel]]` places in `config.local.toml` (a nearby city enabled), per-place radius
- [x] Local comedy — curated `comedians.txt` matched against venue feeds (and Ticketmaster `comedy`); `| comedy` marks a comedy room in `venues.txt`
- [ ] Optional next: `launchd`/cron schedule, and consider `.ics` push vs. note-only
- [ ] Matching aliases from MusicBrainz (e.g. `half alive` → `half·alive`) still unpulled

## Links

- [Sone](https://github.com/lullabyX/Sone)
- [setlist.fm API](https://api.setlist.fm/)
- [Bandsintown](https://developer.bandsintown.com/) (verify access level)
- [MusicBrainz](https://musicbrainz.org/)
- [Working example](https://github.com/fblamanna/TheConcertsTracker)
- [Songkick-acquisition context](https://weareafterglow.app/songkick-alternative.html)
