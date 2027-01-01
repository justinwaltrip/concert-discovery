"""Elapsed-time logging for discovery runs.

Timing goes to stderr, alongside the existing per-artist / per-venue
progress lines, so a slow live run shows where its time went without
changing the digest/``.ics`` outputs on stdout/files.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TextIO


def format_duration(seconds: float) -> str:
    """``1.23s`` under a minute, ``1m 05.50s`` at or above it."""
    if seconds < 60:
        return f"{seconds:.2f}s"
    minutes, secs = divmod(seconds, 60)
    return f"{int(minutes)}m {secs:05.2f}s"


def elapsed(started: float) -> str:
    """Formatted duration since ``time.perf_counter()`` returned ``started``."""
    return format_duration(time.perf_counter() - started)


@contextmanager
def timed(label: str, *, stream: TextIO | None = None) -> Iterator[None]:
    """Log ``timing: <label>: <elapsed>`` to stderr when the block exits.

    The line is printed even if the block raises, so failed phases are
    timed too.
    """
    started = time.perf_counter()
    try:
        yield
    finally:
        print(
            f"  timing: {label}: {elapsed(started)}",
            file=stream if stream is not None else sys.stderr,
        )
