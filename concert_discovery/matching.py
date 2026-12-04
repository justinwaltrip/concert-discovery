"""Loose artist-name matching used to reject noisy provider results.

Containment is token-based, not substring-based: a short artist like ``Ashe``
must not match ``TINASHE``. Tribute/cover/karaoke events are rejected outright
so a "Taylor Swift Punk Rock Cover Band" never lands in the digest.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_PUNCT = re.compile(r"[^a-z0-9 ]+")
_POSSESSIVE = re.compile(r"'s\b")
_TRIBUTE = re.compile(
    r"\b(?:"
    r"cover band|tribute band|tribute|karaoke|"
    r"a tribute to|the music of|"
    r"punk rock cover|string quartet tribute|"
    r"taylor night|taylor party|swiftie|eras night"
    r")\b"
)


def normalize(name: str) -> str:
    s = name.replace("\u2019", "'")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.casefold().replace("&", " and ")
    s = _POSSESSIVE.sub("", s)
    s = s.replace("'", "")
    s = _PUNCT.sub(" ", s)
    return " ".join(s.split())


def is_tribute(name: str) -> bool:
    """True for cover/tribute/karaoke novelty events (not the real artist)."""
    return bool(_TRIBUTE.search(normalize(name)))


def match_rank(a: str, b: str) -> int | None:
    """0 = exact normalized match, 1 = whole-token containment, None = no match.

    Lower is better; used to prefer an exact name over a tribute/cover act.
    """
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return None
    if na == nb:
        return 0
    # Whole-token containment only: "National" matches "The National" but
    # "Ashe" must not match "Tinashe". Very short names (RAYE, Ashe, Emei)
    # need an exact match so "RAYE of Sunshine" is not treated as RAYE.
    if len(na) >= 5 and len(nb) >= 5 and (f" {na} " in f" {nb} " or f" {nb} " in f" {na} "):
        return 1
    return None


def names_match(a: str, b: str) -> bool:
    """True when two artist names plausibly refer to the same act."""
    if is_tribute(b):
        return False
    return match_rank(a, b) is not None


def best_artist(text: str, names: Iterable[str]) -> tuple[str, int] | None:
    """Pick the single tracked artist a line-up string refers to.

    Exact names beat containment, and among containments the longest tracked
    name wins (so "Donald Lawrence" beats "Lawrence"). This fixes events that
    are labelled once per matching artist by a venue feed.
    """
    best: tuple[tuple[int, int], str] | None = None
    for name in names:
        rank = match_rank(name, text)
        if rank is None:
            continue
        key = (rank, -len(normalize(name)))
        if best is None or key < best[0]:
            best = (key, name)
    if best is None:
        return None
    return best[1], best[0][0]
