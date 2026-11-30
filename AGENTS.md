# AGENTS.md

Guidance for agents working in this repo. Read `README.md` first — it holds the current research notes and open decisions.

## What this project is

A "concerts near me for artists I + Marissa listen to" tool. Currently **research notes only** (`README.md`); no code, build system, or tests exist yet. Do not invent commands — add them here once a stack is chosen.

## Hard constraints

- **No account automation.** Never automate against Marissa's or Justin's Tidal account. Manual export only. An artist tracker may be edited by hand.
- **FOSS-first.** Prefer FOSS, actively maintained components. The data backbone should stay FOSS (MusicBrainz); only setlist.fm/Bandsintown are closed + key-gated.
- **Don't build on dead APIs.** Songkick (acquired by Suno, API/export gone) and Bandsintown free/partner tricks are unreliable — verify current access before depending on them. `tidalapi` is dead.
- **Secrets stay out of the repo.** API keys (setlist.fm, etc.) go in env vars / a gitignored file, never committed or logged.

## Intended architecture (from README)

`artist list (file) → MusicBrainz (name → MBID) → setlist.fm (upcoming events, date window) → filter by home location/radius → output`

- Artist list: a hand-curated text/YAML file shared by Justin + Marissa (preferred) — not an API pull.
- Optional: Sone's MCP `get_favorite_artists` (only for Justin's Tidal, Linux box) to populate the list.
- Output: Obsidian note, `.ics`, or RSS/markdown digest; run via launchd/cron.

## Before writing code

Check the "Open decisions" in `README.md` (concert source confirmed, home location + radius, output format, manual vs Sone list) — confirm which are resolved before making structural choices.
