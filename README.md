# concert-discovery

Research notes: finding a FOSS way to get "concerts near me for artists me + Marissa listen to".

- **want**: FOSS, actively maintained, concerts near me for artists we listen to
- **constraint**: no automation against Marissa's Tidal account (or mine beyond manual export); artists added to a tracker by hand if desired
- **researched**: 2026-11-29

## TL;DR

No off-the-shelf FOSS app does this. It's a ~glue-code build: a hand-curated artist list, a FOSS MusicBrainz backbone, and one closed concert source (Ticketmaster), with an optional FOSS Tidal bridge to make the artist list easy to maintain. Everything below is current as of today.

## POC (built 2026-11-29)

Stdlib-only Python (no third-party deps). Pipeline:

`artists.txt → MusicBrainz (name → MBID, cached) → Ticketmaster (upcoming events) → radius + window filter → Markdown digest + .ics`

```sh
make test                              # unit tests
make demo                              # offline fixtures, no API key
TICKETMASTER_API_KEY=... make run      # live
```

Outputs land in `out/`: `digest-YYYY-MM-DD.md` and `concerts.ics`.

Tidal favorites (optional): `--sone-print` lists them, `--sync-sone` writes them into a marked
`[justin]` block in `artists.txt` (hand-written entries and other sections untouched), then runs.

```sh
SONE_MCP_URL=http://127.0.0.1:5577/<token>/mcp python3 -m concert_discovery --sone-print
SONE_MCP_URL=... python3 -m concert_discovery --sync-sone --demo
```

Sone is Linux-only, so on macOS the client talks to it inside Docker: `make sone` (details under
"Running Sone on macOS" below).

Layout: `concert_discovery/` (package), `artists.example.txt` (tracked template; copy to `artists.txt` — gitignored — and edit), `config.toml` (home + radius + window), `fixtures/events.json` (generic demo data, dates relative to today) plus optional gitignored `fixtures/events.local.json` for personal events (merged over the demo set), `tests/`.

Caveats: Ticketmaster is closed + key-gated (free for non-commercial). MusicBrainz is keyless but rate-limited (~1 req/s) and 503s under load (retried). Real home location goes in **`config.local.toml`** (gitignored, deep-merged over `config.toml`); the tracked `[home]` is only a placeholder. `--demo` ignores the local override so fixtures always work.

## What's dead / don't build on this

- no single dominant "FOSS concerts-near-me" tool exists — searches return only stale/abandoned wrappers or non-FOSS apps; whatever we do is glue code
- **Songkick API** — acquired by Suno (AI) late 2025. Public artist-events API + `Export2Excel` lost access. Every GitHub wrapper is archived/frozen (e.g. `songkickr` archived, `python-songkick` last push 2015). Do not use.
- **Bandsintown API** — reportedly moved to **partner-only** access in 2025; the old free `app_id=codingbootcamp` trick likely no longer works. GitHub wrappers are dead (last pushes 2018–2019). Verify before betting on it.
- **tidalapi** (any of the orgs) — 404 / 2021 / archived. Not a path.
- **Concert Archives** (`concertarchives.org`) — has the data (e.g. Raynes @ Crafthouse, 2027-02-20, plus the full 2027 tour) but **not usable as a provider**: no public API (`/data-requests` only offers paid/licensed exports), the `/terms-of-use` "Automated Access and Data Use" clause explicitly bans bots/scrapers that build a dataset or feed a competing/aggregator product, and scripted requests 403 (bot protection). It's unverified user-generated past-concert data with resale-only ticket links. **Legit use:** manually read a band's upcoming list to *seed* `venues.txt` — not in the pipeline.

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
- **Ticketmaster Discovery API** — **chosen for the POC.** Free key, global, per-artist keyword search, venue lat/lon, ticket URLs. Closed + key-gated, but the only dependable "upcoming + city/coords" source verified today. Free for non-commercial use.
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
- [ ] Optional next: `launchd`/cron schedule, and consider `.ics` push vs. note-only

## Links

- [Sone](https://github.com/lullabyX/Sone)
- [setlist.fm API](https://api.setlist.fm/)
- [Bandsintown](https://developer.bandsintown.com/) (verify access level)
- [MusicBrainz](https://musicbrainz.org/)
- [Working example](https://github.com/fblamanna/TheConcertsTracker)
- [Songkick-acquisition context](https://weareafterglow.app/songkick-alternative.html)
