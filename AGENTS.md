# AGENTS.md

Guidance for agents working in this repo. Read `README.md` first — it holds the current research notes and open decisions.

## What this project is

A "concerts near me for artists I + Marissa listen to" tool. A stdlib-only Python POC exists under `concert_discovery/`; research notes and decisions live in `README.md`.

## Commands

```sh
python3 -m unittest discover -s tests -v     # tests (make test)
python3 -m concert_discovery --demo          # offline, fixtures (make demo)
TICKETMASTER_API_KEY=... python3 -m concert_discovery   # live (make run)
uvx ruff check .                             # lint
```

Python 3.11+ (uses `tomllib`). No third-party runtime dependencies. Outputs go to `out/` (gitignored).

## Hard constraints

- **No account automation.** Never automate against Marissa's or Justin's Tidal account. Manual export only. An artist tracker may be edited by hand.
- **FOSS-first.** Prefer FOSS, actively maintained components. The data backbone stays FOSS (MusicBrainz); concert data comes primarily from venue/promoter calendars. Ticketmaster is optional and now company/partner-gated.
- **Don't build on dead APIs.** Songkick, Bandsintown (403 keyless), SeatGeek (403 keyless), and setlist.fm for *upcoming* (API has only past setlists) are dead/unsuitable — verified 2026-11-29.
- **Don't use JamBase.** Do not build on or suggest JamBase Data (closed, key-gated aggregator) as a provider.
- **Secrets stay out of the repo.** API keys (`TICKETMASTER_API_KEY`, etc.) go in env vars / a gitignored file, never committed or logged.

## Architecture

`artists.txt → MusicBrainz (name → MBID, cached) → ticketmaster and/or feeds providers → radius + window filter (home + travel cities) → Markdown digest + .ics`

- Artist list: hand-curated, sectioned text file (`artists.txt`, gitignored; start from `artists.example.txt`) shared by Justin + Marissa. Personal fixtures live in gitignored `fixtures/events.local.json`, merged over the tracked demo data.
- Optional: Sone's MCP `get_favorite_artists` (Justin's Tidal) only to populate the list.
  `concert_discovery/sone.py` is the stdlib client; `--sone-print` / `--sync-sone` use it, and
  `--sync-sone` rewrites only the marked managed block in `artists.txt`.
- Sone is Linux-only, so on macOS it runs as the prebuilt amd64 build in Docker
  (`sone-container/`, `make sone` → MCP on 5577, VNC on 5900). It has no headless mode: the MCP server
  starts inside the GUI process after a Tidal login. See README's "Running Sone on macOS".

- Venue watchlist rows are `name | adapter | url [| lat,lon [| kind]]`; `kind` is
  `music` (default, searched for `artists.txt`) or `comedy` (searched for `comedians.txt`,
  skipped for music matching). Comedians are curated like artists in gitignored
  `comedians.txt` (tracked `comedians.example.txt`), matched by name against all watched
  calendars, and labeled `(comedy)` in the digest/.ics. Providers take a `kind="music"|"comedy"`
  argument on `upcoming()`.
- Providers compose: `--provider ticketmaster,feeds` (config `[provider] name`). `feeds` reads the
  gitignored `venues.txt` watchlist (`.example` tracked) with `wp-posts`, `promowest`,
  `jsonld-listing`, `jsonld-sitemap`, `mrsmalls`, `tribe` (The Events Calendar REST),
  `squarespace`, `capa` (CAPA/Tessitura REST), `nfl-events` (NFL club calendars),
  `opendate` (Opendate venue listings), and `rss`/`rss-rendered` (Carbonhouse/Trust
  event feeds) adapters. Feed/rendered
  responses are cached under `cache/feeds/` for an hour (`[cache] ttl_seconds`; `--refresh`
  bypasses), parsed JSON-LD event pages for a week.
- Nearby-city travel lives in `[[travel]]` tables (gitignored `config.local.toml`); an event is kept
  within any place's radius.
- Tests use `unittest`; the offline `fixture` provider keeps `--demo` runnable with no key.

## Before writing code

Check the "Open decisions" in `README.md`. Real home location lives in gitignored `config.local.toml` (deep-merged over `config.toml`) — never commit a real location; keep the tracked `[home]` a placeholder.

The gitignored local files (`venues.txt`, `artists.txt`, `comedians.txt`, `config.local.toml`, `fixtures/events.local.json`) are persisted in the private repo `justinwaltrip/concert-discovery-local`, checked out as a sibling directory and symlinked in by `make link-local`. `make sync-local` commits and pushes any changes there. Never stage them here (even with `git add -f`).

**Examples are New York–based.** Tracked examples — venues, cities, coordinates, test fixtures, docs, and the `.example` templates — should read as a generic NYC setup. The real home metro and its venues belong only in gitignored local files (`config.local.toml`, `venues.txt`, `fixtures/*.local.json`), never in tracked code, tests, or docs.
