# concert-discovery

Research notes: finding a FOSS way to get "concerts near me for artists me + Marissa listen to".

- **want**: FOSS, actively maintained, concerts near me for artists we listen to
- **constraint**: no automation against Marissa's Tidal account (or mine beyond manual export); artists added to a tracker by hand if desired
- **researched**: 2026-11-29

## TL;DR

No off-the-shelf FOSS app does this. It's a ~glue-code build over two closed data providers (artist list + concerts), with an optional FOSS Tidal bridge to make the artist list easy to maintain. Everything below is current as of today.

## What's dead / don't build on this

- no single dominant "FOSS concerts-near-me" tool exists — searches return only stale/abandoned wrappers or non-FOSS apps; whatever we do is glue code
- **Songkick API** — acquired by Suno (AI) late 2025. Public artist-events API + `Export2Excel` lost access. Every GitHub wrapper is archived/frozen (e.g. `songkickr` archived, `python-songkick` last push 2015). Do not use.
- **Bandsintown API** — reportedly moved to **partner-only** access in 2025; the old free `app_id=codingbootcamp` trick likely no longer works. GitHub wrappers are dead (last pushes 2018–2019). Verify before betting on it.
- **tidalapi** (any of the orgs) — 404 / 2021 / archived. Not a path.

## The Tidal bridge (only if you want Tidal auto-pull on *your* machine)

- `lullabyX/Sone` — 561⭐, **GPL-3.0**, pushed **2026-11-24** (genuinely alive), nix flake. Native Tauri Tidal client (Linux).
- It ships a **built-in MCP server** (default **off**, HTTP, default port **5577**, token = auto-UUID in settings). Tools include:
  - `get_favorite_artists` ← "the user's favorite artists" (this is the usable "do I listen to this?" list)
  - `get_favorite_albums`, `get_favorite_tracks`
  - `get_user_playlists`, `get_playlist_tracks`
  - `get_artist_top_tracks`, `search_tracks/albums/artists`
- Implication: if *you* run Sone on your Linux box, "get my Tidal favorites as a list" is a one-call MCP `tools/call` — no reverse-engineering. Enable MCP in Sone settings, grab its token, call `http://<linux-host>:5577/mcp`.
- Still **does not** solve the concert half; it only replaces the manual artist list.

## Artist list source (pick one)

1. **Manual curated list** (recommended) — a text/YAML file of ~15–40 artists, dedup'd across me + Marissa. Zero fragile deps. Maintains itself as a file; add/remove by hand whenever, including Marissa's tastes.
2. **Sone MCP `get_favorite_artists`** — auto, but only for *your* Tidal; you'd paste Marissa's favorites in manually anyway. Extra moving part, no benefit unless your library changes a lot.

## Concert source (pick one — the actual "near me" data)

- **setlist.fm API** — free key, non-commercial. Upcoming concerts per artist; key by **MusicBrainz MBID**. Most open option. Live evidence: `Selbi182/SetlistFmToSpotifyPlaylist` (50⭐, MIT, pushed 2026-11) runs against it. Working example: `fblamanna/TheConcertsTracker` (13⭐, but unmaintained, 2022).
- **Bandsintown artist-events API** — upcoming events per artist (search artist → events). Better venue/coverage, but partner-only gate + artist-by-artist calls. Verify before committing.
- **MusicBrainz** — fully FOSS (MetaBrainz), name → MBID. Use as the join-key resolver into setlist.fm regardless of which concert source you pick.

## Proposed shape (if you build it)

- artist list (file) → MusicBrainz (name → MBID) → setlist.fm (upcoming events, date window) → filter by home location/radius → output
- output options: Obsidian note, `.ics` calendar, RSS/markdown digest; run via launchd/cron
- all FOSS data backbone (MusicBrainz); only setlist.fm/Bandsintown are closed + key-gated
- Marissa's artists: a section in the same artist file — no account access needed

## Open decisions (blockers to building)

- [ ] Confirm a concert source returns "upcoming + city/lat-lon" today (test setlist.fm key first; fall back to Bandsintown)
- [ ] Home location + radius that counts as "near"
- [ ] Output: weekly note / calendar / push — which?
- [ ] Keep a manual artist list, or wire Sone MCP in for the half that's yours?

## Links

- [Sone](https://github.com/lullabyX/Sone)
- [setlist.fm API](https://api.setlist.fm/)
- [Bandsintown](https://developer.bandsintown.com/) (verify access level)
- [MusicBrainz](https://musicbrainz.org/)
- [Working example](https://github.com/fblamanna/TheConcertsTracker)
- [Songkick-acquisition context](https://weareafterglow.app/songkick-alternative.html)
