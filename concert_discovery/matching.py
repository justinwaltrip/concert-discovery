"""Loose artist-name matching used to reject noisy provider results."""

from __future__ import annotations

import re
import unicodedata

_PUNCT = re.compile(r"[^a-z0-9 ]+")


def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = s.casefold().replace("&", " and ")
    s = _PUNCT.sub(" ", s)
    return " ".join(s.split())


def match_rank(a: str, b: str) -> int | None:
    """0 = exact normalized match, 1 = containment, None = no match.

    Lower is better; used to prefer an exact name over a tribute/cover act.
    """
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return None
    if na == nb:
        return 0
    # One is a containment of the other (e.g. "The National" vs "National").
    if len(na) >= 4 and len(nb) >= 4 and (na in nb or nb in na):
        return 1
    return None


def names_match(a: str, b: str) -> bool:
    """True when two artist names plausibly refer to the same act."""
    return match_rank(a, b) is not None
