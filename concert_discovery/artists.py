"""Parse the hand-curated artist list.

Format (plain text, zero deps so it stays easy to hand-edit):

    # comments and blank lines are ignored
    [justin]
    Phoebe Bridgers
    Big Thief

    [marissa]
    Taylor Swift

    [shared]
    The National
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Artist:
    name: str
    section: str


def parse_artists(text: str) -> list[Artist]:
    artists: list[Artist] = []
    section = "unsectioned"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip() or section
            continue
        artists.append(Artist(name=line, section=section))
    return artists


def load_artists(path: str | Path) -> list[Artist]:
    return parse_artists(Path(path).read_text(encoding="utf-8"))


def upsert_block(
    text: str,
    names: list[str],
    *,
    section: str = "justin",
    marker: str = "sone favorites (auto-managed, do not edit)",
) -> str:
    """Replace (or append) an auto-managed block, leaving hand edits untouched.

    The block is delimited by `# >>> <marker>` / `# <<< <marker>` lines so
    repeated syncs stay idempotent and never reorder the rest of the file.
    """
    start_marker = f"# >>> {marker}"
    end_marker = f"# <<< {marker}"
    block = [start_marker, f"[{section}]", *names, end_marker]
    lines = text.splitlines()

    start = next((i for i, line in enumerate(lines) if line.strip().startswith(start_marker)), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            lines.append("")
        out = lines + block
    else:
        end = next(
            (i for i in range(start + 1, len(lines)) if lines[i].strip().startswith(end_marker)),
            None,
        )
        out = lines[:start] + block + (lines[end + 1 :] if end is not None else [])

    return "\n".join(out).rstrip("\n") + "\n"


def unique_names(artists: list[Artist]) -> list[str]:
    """Dedupe case-insensitively, preserving first-seen order."""
    seen: set[str] = set()
    names: list[str] = []
    for artist in artists:
        key = artist.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        names.append(artist.name)
    return names
