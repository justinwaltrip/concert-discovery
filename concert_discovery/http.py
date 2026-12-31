"""Tiny JSON-over-HTTP helper using only the standard library."""

from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from typing import Any


class HTTPError(RuntimeError):
    def __init__(self, status: int, url: str, body: str = "") -> None:
        self.status = status
        self.url = url
        self.body = body
        super().__init__(f"HTTP {status} for {url}")


class _RateLimiter:
    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._last = 0.0

    def wait(self) -> None:
        if self.min_interval <= 0:
            return
        delta = time.monotonic() - self._last
        if delta < self.min_interval:
            time.sleep(self.min_interval - delta)
        self._last = time.monotonic()


def get_json(
    base_url: str,
    params: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    limiter: _RateLimiter | None = None,
    timeout: float = 30.0,
) -> Any:
    return json.loads(
        get_text(
            base_url, params, headers=headers, limiter=limiter, timeout=timeout
        )
    )


def _decode_body(raw: bytes, content_encoding: str | None) -> bytes:
    """Decompress a response body when the server encoded it.

    ``urllib`` does not decompress on its own, so a gzip/deflate body used
    to be decoded as UTF-8 garbage (and then cached as such). Sniff the
    gzip magic as a fallback for edges that compress without labelling it.
    """
    enc = (content_encoding or "").strip().lower()
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    if "deflate" in enc:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            try:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
            except zlib.error:
                return raw
    return raw


def _charset(content_type: str | None) -> str:
    for part in (content_type or "").split(";")[1:]:
        if part.strip().lower().startswith("charset="):
            return part.split("=", 1)[1].strip().strip('"') or "utf-8"
    return "utf-8"


def get_text(
    base_url: str,
    params: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    limiter: _RateLimiter | None = None,
    timeout: float = 30.0,
    retries: int = 3,
) -> str:
    url = base_url
    if params:
        url = f"{base_url}?{urllib.parse.urlencode(params)}"
    if limiter:
        limiter.wait()

    merged = {"Accept-Encoding": "gzip, deflate", **(headers or {})}
    req = urllib.request.Request(url, headers=merged)
    for attempt in range(max(1, retries)):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = _decode_body(resp.read(), resp.headers.get("Content-Encoding"))
                return raw.decode(_charset(resp.headers.get("Content-Type")), "replace")
        except urllib.error.HTTPError as exc:
            # Rate-limited / transient: back off and retry, honouring
            # Retry-After when present, before giving up.
            if exc.code in (429, 503) and attempt < retries - 1:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    delay = float(retry_after) if retry_after else 2.0 * (attempt + 1)
                except ValueError:
                    delay = 2.0 * (attempt + 1)
                time.sleep(min(delay, 30.0))
                continue
            body = ""
            try:
                body = _decode_body(exc.read(), None).decode("utf-8", "replace")[:500]
            except Exception:  # noqa: BLE001, S110 - best-effort body
                pass
            raise HTTPError(exc.code, url, body) from exc
    raise RuntimeError(f"unreachable: {url}")  # pragma: no cover


def make_limiter(min_interval: float) -> _RateLimiter:
    return _RateLimiter(min_interval)
